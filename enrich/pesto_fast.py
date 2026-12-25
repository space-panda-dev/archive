"""PESTO's pitch and confidence with less arithmetic, for f0-pesto and
vocal-contour.

Nearly all of PESTO's time goes on its encoder, not its spectral front end:
three convolutions of 39 taps along frequency (40 channels), and one of 1,040
taps that is really a matrix. `PestoRows` computes the same encoder from the
same weights another way: the 39-tap convolutions as products of Fourier
transforms, the last as the matrix it is, and a few rows at a time so that the
work stays in the processor's cache.

The front end and the confidence are the model's own modules run on the same
input, so the confidence is bit for bit what the model gives. The pitch
differs by float32 rounding: test_f0.py holds it to the model's.

Only the mir-1k_g7 checkpoint's shape is known here; another is refused.
PyTorch is imported when a `PestoRows` is made, not when this module is.
"""

from __future__ import annotations

from math import log
from typing import Any

ROWS = 32          # rows of the encoder at a time
TRANSFORM = 256    # at least bins + taps // 2, so nothing wraps into the bins kept


class PestoRows:
    """A loaded PESTO model, called with 16 kHz mono float32 audio."""

    def __init__(self, model: Any) -> None:
        import torch

        encoder = model.encoder
        convolutions = [encoder.conv1[0], *(layer[0] for layer in encoder.prefilt_layers)]
        self.bins, self.taps = encoder.layernorm.normalized_shape[-1], convolutions[0].kernel_size[0]
        slopes = {m.negative_slope for m in encoder.modules() if isinstance(m, torch.nn.LeakyReLU)}
        if (model.reduction, encoder.residual, len(convolutions), self.bins, self.taps, slopes) != (
                "alwa", True, 3, 219, 39, {0.3}):
            raise ValueError("this PESTO model is not of the shape pesto_fast knows")
        self.torch, self.model = torch, model
        with torch.no_grad():
            # Conv1d correlates, so the taps are reversed to convolve: [frequency, in, out].
            self.filters = [(torch.fft.rfft(c.weight.flip(-1), TRANSFORM).permute(2, 1, 0).contiguous(),
                             c.bias.reshape(1, -1, 1)) for c in convolutions]
            taps = encoder.fc.weight.reshape(-1)
            pad = encoder.fc.padding[0]
            inputs, outputs = len(taps) - pad, pad + 1
            self.last = taps[torch.arange(inputs)[:, None] - torch.arange(outputs)[None, :] + pad].contiguous()

    def __call__(self, audio: Any, rows: int | None = None) -> tuple[Any, Any]:
        """The pitch in Hz and the confidence, one row per 10 ms, as numpy
        arrays; only the first `rows` when given. A row hears only the 128 ms
        either side of it, so those are the rows of the whole."""
        from pesto.utils import reduce_activations

        torch, model = self.torch, self.model
        with torch.inference_mode():
            # As PESTO.forward does, up to the encoder.
            x = model.preprocessor(torch.from_numpy(audio), sr=16000).flatten(0, 1)
            energy = x.mul_(log(10) / 10.).exp().squeeze_(1)
            confidence = model.confidence(energy).reshape(-1)[:rows]
            x = model.crop_cqt(x)[:rows]
            shift = round(model.shift.item() * model.bins_per_semitone)
            pitch = torch.cat([reduce_activations(self.encode(part).roll(-shift, -1), reduction="alwa")
                               for part in x.split(ROWS)])
            return (440 * 2 ** ((pitch - 69) / 12)).numpy(), confidence.numpy()

    def encode(self, x: Any) -> Any:
        """The encoder's activations, [rows, pitches], as Resnet1d.forward."""
        relu = self.torch.nn.functional.leaky_relu
        x = self.model.encoder.layernorm(x)
        x = relu(self.convolve(x, 0), 0.3)
        for layer in (1, 2):
            x = relu(self.convolve(x, layer), 0.3) + x
        x = self.model.encoder.conv_layers(x)
        return self.torch.softmax(x.flatten(1) @ self.last, dim=-1)

    def convolve(self, x: Any, layer: int) -> Any:
        fft, (filters, bias) = self.torch.fft, self.filters[layer]
        spectrum = fft.rfft(x, TRANSFORM).permute(2, 0, 1).contiguous()
        out = fft.irfft(self.torch.bmm(spectrum, filters).permute(1, 2, 0).contiguous(), TRANSFORM)
        first = self.taps // 2
        return out[..., first:first + self.bins] + bias

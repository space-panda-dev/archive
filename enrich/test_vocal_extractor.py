"""Real extractor protocol and bank/cache tests with only model calls mocked."""
from __future__ import annotations
import importlib.util
import io
import json
import os
import subprocess
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import bank
import extract
import support

DIRECTORY = Path(__file__).parent / 'extractors/vocal-contour'
spec = importlib.util.spec_from_file_location('extract_contour', DIRECTORY / 'extract_contour.py')
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)

FAKE = r'''#!{python}
import importlib.util, os, sys
if os.path.basename(sys.argv[1]) != 'extract_contour.py':
    os.execv({fallback}, [{fallback}, *sys.argv[1:]])
spec = importlib.util.spec_from_file_location('extract_contour', sys.argv[1])
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
import numpy as np
class Models:
    software = [dict(name='mock-acoustic-models',version='1')]
    def __init__(self, config): pass
    def pitch(self, audio, rows):
        return np.full(rows,440.),np.full(rows,.9)
    def moving_pitch(self, audio): return np.full(len(audio)//240+1,440.)
    def boundaries(self, audio, f0): return [1., 2., 6., 12.]
p.Models = Models
# Only external provisioning checks are bypassed; real decode/window/core/write.
p.settings = lambda values: values
sys.exit(p.main(sys.argv[2:]))
'''


def fake_python(directory: Path, fallback: Path | None = None) -> Path:
    p = directory / 'fake-vocal-python'
    p.write_text(FAKE.replace('{python}', sys.executable).replace('{fallback}', repr(str(fallback or sys.executable))))
    p.chmod(0o755)
    return p


@support.needs_ffmpeg
class VocalExtractor(unittest.TestCase):
    def test_registered_extractor_tail_coverage_typed_features_and_cache_hit(self):
        directory = Path(tempfile.mkdtemp(prefix='bank-vocal-'))
        self.addCleanup(shutil.rmtree, directory, True)
        # Crossing20s exercises separate contexts and a partial final target.
        audio = support.sine_wav(directory / 'tone.wav', 16000, '20.075')
        argv = ['run','vocal-contour','--content',str(audio),'--bank',str(directory/'bank'),
                '--program',f'f0-python={fake_python(directory)}']
        out = io.StringIO()
        with redirect_stdout(out):
            code = extract.main(argv)
        self.assertEqual(code, 0, out.getvalue())
        entry = bank.Bank(directory/'bank').entry(bank.file_digest(audio), 'vocal-contour')
        self.assertEqual(entry.series('pitch').shape, (2008,1))
        self.assertEqual(entry.series('held').shape, (2008,1))
        self.assertTrue(entry.items('notes'))
        self.assertGreater(entry.scalar('voiced_fraction'), .5)
        provenance = json.loads((entry.path/'provenance.json').read_text())
        self.assertEqual(len(provenance['windows']), 2)
        self.assertEqual(provenance['windows'][0]['boundary_context'][0], 0)
        self.assertIn('uncertain_regions', provenance['windows'][0]['note_reading'])
        tail = provenance['windows'][1]
        self.assertEqual(tail['samples'], 1200)
        self.assertEqual(tail['pitch_context_decoded_samples'], 1200)
        self.assertEqual(tail['pitch_padded_samples'], 480000)
        self.assertNotEqual(tail['pitch_decoded_pcm_sha256'], tail['pitch_pcm_sha256'])
        self.assertEqual(provenance['recipe']['tail_context'], 'zero-pad-to-context')
        self.assertLessEqual(max(n['end'] for n in entry.items('notes')),20.075)
        with patch.object(extract.subprocess, 'Popen', side_effect=AssertionError('cache reran process')):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(extract.main(argv), 0)
            self.assertEqual(json.loads(out.getvalue())['extractors']['vocal-contour']['status'], 'hit')

    def test_the_models_hear_a_quiet_context_turned_up_as_f0_pesto_does(self):
        import numpy
        sys.path.insert(0, str(DIRECTORY.parent / 'f0-pesto'))
        import f0_pesto
        self.assertEqual((program.GAIN_TARGET_DB, program.GAIN_LIMIT_DB),
                         (f0_pesto.GAIN_TARGET_DB, f0_pesto.GAIN_LIMIT_DB))
        for amplitude in (.5, .03, .001, 0.):
            tone = {rate: (amplitude * numpy.sin(2 * numpy.pi * 220 * numpy.arange(2 * rate) / rate)).astype('f4')
                    for rate in (16000, 24000)}
            gain = program.gain_of(tone[16000], 16000)
            self.assertAlmostEqual(gain, f0_pesto.gain_of(tone[16000]), places=4)
            self.assertAlmostEqual(gain, program.gain_of(tone[24000], 24000), places=1)
        loud = numpy.full(1600, .5, 'f4')
        self.assertIs(program.turned_up(loud, 0), loud)

        directory = Path(tempfile.mkdtemp(prefix='bank-vocal-'))
        self.addCleanup(shutil.rmtree, directory, True)
        audio = directory / 'quiet.wav'
        subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=220:duration=3',
                        '-af', 'volume=0.2', '-ar', '16000', str(audio)], check=True)
        heard = []

        class Models:
            def pitch(self, given, rows):
                heard.append(given)
                return numpy.full(rows, 220.), numpy.full(rows, .9)

            def moving_pitch(self, given):
                return numpy.full(len(given) // 240 + 1, 220.)

            def boundaries(self, given, f0):
                heard.append(given)
                return []

        window, = program.measure(str(audio), Models())['windows']
        self.assertGreater(window['pitch_gain_db'], 10)
        for given, rate in zip(heard, (16000, 24000)):
            self.assertAlmostEqual(float(numpy.percentile(program.levels(given[:rate * 3], 300), 99)), -15, delta=.5)
        # The reading's own reference level is the audio's, not what the models heard.
        self.assertAlmostEqual(window['gesture']['reference_level_db'], -15 - window['pitch_gain_db'], delta=.5)

    def test_a_model_that_cannot_change_a_target_is_not_run_and_the_reading_is_the_same(self):
        import numpy
        directory = Path(tempfile.mkdtemp(prefix='bank-vocal-'))
        self.addCleanup(shutil.rmtree, directory, True)
        audio = support.sine_wav(directory / 'tone.wav', 16000, '99.5')
        # What PESTO hears in each 20 s target: nothing voiced; a pitch held
        # over its whole run; six voiced rows; a voiced glide; vibrato.
        rows = numpy.arange(2000)
        glide = 220 * 2 ** (rows / 200)
        vibrato = 220 * 2 ** (numpy.sin(rows / 3) / 12)
        lines = [(numpy.full(2000, 220.), numpy.full(2000, .3)), (numpy.full(2000, 220.), numpy.where((rows >= 100) & (rows < 1900), .9, .1)),
                 (numpy.full(2000, 220.), numpy.where((rows >= 500) & (rows < 506), .9, .1)),
                 (numpy.minimum(glide, 900), numpy.where((rows >= 100) & (rows < 400), .9, .1)),
                 (vibrato, numpy.where(rows % 300 < 200, .9, .1))]

        class Models:
            def __init__(self):
                self.target, self.ran = -1, []

            def pitch(self, given, count):
                self.target += 1
                pitch, confidence = lines[self.target]
                return pitch[:count], confidence[:count]

            def moving_pitch(self, given):
                self.ran.append((self.target, 'rmvpe'))
                return numpy.full(len(given) // 240 + 1, 333.)

            def boundaries(self, given, f0):
                self.ran.append((self.target, 'rwbd'))
                return numpy.arange(0, 30, .33).tolist()

        chosen, always = Models(), Models()
        got = program.measure(str(audio), chosen)
        with patch.object(program.core, 'needs', lambda gesture: (True, True)):
            whole = program.measure(str(audio), always)
        self.assertEqual(len(always.ran), 10)
        self.assertEqual(chosen.ran, [(1, 'rmvpe'), (1, 'rwbd'), (2, 'rmvpe'), (3, 'rmvpe'), (3, 'rwbd'), (4, 'rmvpe'), (4, 'rwbd')])
        for name in ('new_render_midi', 'voiced', 'held', 'confidence'):
            numpy.testing.assert_array_equal(got['frames'][name], whole['frames'][name], err_msg=name)
        self.assertEqual((got['notes'], got['attacks']), (whole['notes'], whole['attacks']))
        self.assertTrue(got['notes'] and got['attacks'])
        windows = got['windows']
        self.assertEqual([w['rmvpe'] == program.RUN for w in windows], [False, True, True, True, True])
        self.assertEqual([w['rwbd'] == program.RUN for w in windows], [False, True, False, True, True])
        self.assertEqual(windows[0]['rmvpe'], program.NOT_NEEDED)
        # The context of a model that did not run is not claimed to have been heard.
        self.assertEqual(['boundary_context' in w for w in windows], [False, True, True, True, True])

    def test_the_second_pitch_is_read_from_the_target_not_from_the_start_of_its_context(self):
        import numpy
        directory = Path(tempfile.mkdtemp(prefix='bank-vocal-'))
        self.addCleanup(shutil.rmtree, directory, True)
        audio = support.sine_wav(directory / 'tone.wav', 16000, '45')

        class Models:
            """PESTO hears a glide everywhere; RMVPE's row k of a context is 200 + k / 10 Hz."""
            def pitch(self, given, rows):
                return 220 * 2 ** (numpy.arange(rows) / 200 % 1), numpy.full(rows, .9)

            def moving_pitch(self, given):
                return 200 + numpy.arange(len(given) // 240 + 1) / 10

            def boundaries(self, given, f0):
                self.given = f0
                return []

        frames = program.measure(str(audio), Models())['frames']
        for start, before in ((0, 0), (20, 5), (40, 5)):
            rows = numpy.flatnonzero(frames['replacement'][start * 100:(start + 20) * 100])
            self.assertTrue(len(rows))
            numpy.testing.assert_allclose(frames['rmvpe_f0_hz'][start * 100 + rows], 200 + (rows + before * 100) / 10)

    def test_import_preserves_matcher_thread_policy_and_does_not_load_numpy(self):
        # Start without NumPy or cover imported: adapter discovery must not
        # choose a numerical runtime for unrelated commands in the process.
        script = """
import importlib.util, os, sys
from pathlib import Path
path = Path('extractors/vocal-contour/extract_contour.py')
spec = importlib.util.spec_from_file_location('extract_contour', path)
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)
assert 'numpy' not in sys.modules, 'adapter import eagerly loaded NumPy'
for key in ('OPENBLAS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMBA_NUM_THREADS'):
    assert os.environ[key] == '1', (key, os.environ[key])
import cover
assert cover.blas_runtime().endswith(', 1 thread'), cover.blas_runtime()
assert cover.software()
print('one-thread matcher preserved')
"""
        env = dict(os.environ)
        for key in ('OPENBLAS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMBA_NUM_THREADS'):
            env[key] = '1'
        completed = subprocess.run([sys.executable, '-c', script], cwd=DIRECTORY.parents[1],
                                   env=env, text=True, capture_output=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), 'one-thread matcher preserved')

    def test_cli_selects_two_threads_without_import_time_model_loading(self):
        script = """
import os, runpy, sys
sys.argv = ['extract_contour.py']
try:
    runpy.run_path('extractors/vocal-contour/extract_contour.py', run_name='__main__')
except SystemExit as exc:
    assert exc.code == 1  # No request: usage fails before model loading.
for key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'NUMBA_NUM_THREADS'):
    assert os.environ[key] == '2', (key, os.environ[key])
assert 'numpy' not in sys.modules
print('two-thread CLI policy preserved')
"""
        completed = subprocess.run([sys.executable, '-c', script], cwd=DIRECTORY.parents[1],
                                   text=True, capture_output=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), 'two-thread CLI policy preserved')

    def test_operator_model_configuration_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'configure'):
            program.settings(program.parameters())
        changed = {**program.parameters(), 'target_seconds': 10}
        with self.assertRaisesRegex(ValueError, 'fixed recipe'):
            program.settings(changed)

    def test_model_code_pin_changes_with_source(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory); (p/'model.py').write_text('a=1\n')
            first=program.code_digest(p)
            (p/'cache.bin').write_bytes(b'ignored')
            self.assertEqual(first, program.code_digest(p))
            (p/'model.py').write_text('a=2\n')
            self.assertNotEqual(first, program.code_digest(p))

if __name__ == '__main__':
    unittest.main()

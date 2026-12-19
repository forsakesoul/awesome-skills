import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "colab-h3" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import render_explainer  # noqa: E402
import run_explainer_cli  # noqa: E402
import tts_kokoro  # noqa: E402


class TestKokoroTextNormalization(unittest.TestCase):
    def test_splits_chinese_sentences_and_adapts_acronyms(self):
        src = "大家好，今天是2026年12月7日。通过 API 在 GPU 上占用 3.5 GB 显存。结束！"
        out = tts_kokoro.normalize_kokoro_text(src)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0], "大家好，今天是2026年12月7日。")
        self.assertIn("诶批艾", lines[1])
        self.assertIn("吉批优", lines[1])
        self.assertIn("3.5 吉比", lines[1])
        self.assertNotIn("API", out)
        self.assertNotIn("GPU", out)
        self.assertNotIn("GB", out)

    def test_collect_missing_clips(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "voiceover" / "zh").mkdir(parents=True)
            (proj / "voiceover" / "zh" / "s1.mp3").write_bytes(b"ok")
            (proj / "film.json").write_text(
                json.dumps({
                    "languages": ["zh"],
                    "shots": [
                        {"id": "s1", "narration": "第一句。"},
                        {"id": "s2", "narration": "第二句。"},
                        {"id": "s3"},
                    ],
                }),
                encoding="utf-8",
            )
            missing = tts_kokoro.collect_missing_clips(proj)
            self.assertEqual(len(missing), 1)
            self.assertEqual(missing[0]["shot_id"], "s2")
            self.assertEqual(missing[0]["lang"], "zh")

    def test_collect_missing_clips_reads_per_language_narration(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "film.json").write_text(
                json.dumps({
                    "languages": ["zh", "en"],
                    "shots": [{"id": "s1", "narration": {"zh": "第一句。"}}],
                }),
                encoding="utf-8",
            )
            missing = tts_kokoro.collect_missing_clips(proj)
            self.assertEqual([(m["lang"], m["text"]) for m in missing], [("zh", "第一句。")])

    def test_narration_parts_accepts_string_object_and_per_language(self):
        parts = tts_kokoro.narration_parts
        self.assertEqual(parts("你好。", "zh"), ("你好。", "你好。"))
        self.assertEqual(parts({"say": "那卡玛", "text": "Nakama"}, "zh"), ("那卡玛", "Nakama"))
        self.assertEqual(parts({"zh": {"say": "那卡玛", "text": "Nakama"}}, "zh"), ("那卡玛", "Nakama"))
        self.assertEqual(parts({"zh": "你好。"}, "zh"), ("你好。", "你好。"))
        self.assertEqual(parts({"zh": "你好。"}, "en"), ("", ""))

    def test_collect_missing_clips_speaks_say_and_carries_lexicon(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "film.json").write_text(json.dumps({
                "languages": ["zh"], "voiceover": {"lexicon": {"Herdr": "赫德里"}},
                "shots": [{"id": "s1", "narration": {"zh": {"say": "在 Herdr 里。", "text": "在 Herdr 里。"}}}],
            }), encoding="utf-8")
            (clip,) = tts_kokoro.collect_missing_clips(proj)
            self.assertEqual(clip["text"], "在 Herdr 里。")
            self.assertEqual(clip["lexicon"], {"Herdr": "赫德里"})

    def test_lexicon_replaces_whole_words_longest_first_and_keeps_builtins(self):
        out = tts_kokoro.normalize_kokoro_text(
            "Herdr 与 Herdr2 用 API。", {"Herdr": "赫德里", "Herdr2": "赫德里二"})
        self.assertEqual(out, "赫德里 与 赫德里二 用 诶批艾。")
        self.assertEqual(tts_kokoro.normalize_kokoro_text("Herdr。"), "Herdr。")

    def test_split_lexicon_separates_ipa_from_text(self):
        text, ipa = tts_kokoro.split_lexicon({"Herdr": "/hˈɜɹdəɹ/", "Nakama": "那卡玛", "x": "/"})
        self.assertEqual(text, {"Nakama": "那卡玛", "x": "/"})
        self.assertEqual(ipa, {"herdr": "hˈɜɹdəɹ"})

    def test_ipa_entries_are_not_text_replaced(self):
        out = tts_kokoro.normalize_kokoro_text("在 Herdr 里。", {"Herdr": "/hˈɜɹdəɹ/"})
        self.assertEqual(out, "在 Herdr 里。")

    def test_en_callable_hits_ipa_words_and_phrases_case_insensitively(self):
        g2p = lambda t: f"<{t}>"
        call = tts_kokoro.make_en_callable(g2p, {"herdr": "H", "claude code": "CC"})
        self.assertEqual(call("Herdr"), "H")
        self.assertEqual(call("claude CODE"), "CC")
        self.assertEqual(call("Codex Claude Code"), "<Codex> CC")
        self.assertEqual(call("the Herdr app"), "<the> H <app>")

    def test_en_callable_without_hit_passes_whole_segment_to_g2p(self):
        call = tts_kokoro.make_en_callable(lambda t: f"<{t}>", {"herdr": "H"})
        self.assertEqual(call("don't stop"), "<don't stop>")
        self.assertEqual(tts_kokoro.make_en_callable(lambda t: f"<{t}>", {})("Owner"), "<Owner>")

    def test_storyboard_note_reads_subtitle_text_of_object_narration(self):
        import storyboard
        narration = {"zh": {"say": "那卡玛", "text": "Nakama"}}
        self.assertEqual(storyboard.caption_text(narration), "Nakama")
        self.assertEqual(storyboard.caption_text("纯字符串"), "纯字符串")
        self.assertEqual(storyboard.caption_text(None), "")

    def test_command_voiceover_points_motion_use_at_bridge(self):
        vo = tts_kokoro.command_voiceover("/venv/bin/python", "zm_yunxi", ["zh"])
        self.assertEqual(vo["engine"], "command")
        self.assertEqual(vo["command"][0], "/venv/bin/python")
        self.assertEqual(vo["command"][-1], "--bridge")
        self.assertEqual(vo["voices"], {"zh": "zm_yunxi"})


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required")
class TestFinishVideoSizeTarget(unittest.TestCase):
    def test_output_never_exceeds_target_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "src.mp4", Path(tmp) / "out.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=6",
                            "-f", "lavfi", "-i", "anoisesrc=d=6:c=pink:a=0.1", "-c:v", "libx264", "-crf", "12",
                            "-c:a", "aac", str(src)], check=True)
            subprocess.run([sys.executable, str(SCRIPTS_DIR / "finish_video.py"), str(src), str(out),
                            "--target-mb", "0.25", "--abr", "32"], check=True, capture_output=True)
            self.assertLessEqual(out.stat().st_size, 250_000)


class TestCosyvoiceEngine(unittest.TestCase):
    def test_clip_key_depends_on_say_and_lexicon(self):
        import tts_cosyvoice
        a = tts_cosyvoice.clip_key("用 Herdr", {})
        self.assertEqual(a, tts_cosyvoice.clip_key("用 Herdr", {}))
        self.assertNotEqual(a, tts_cosyvoice.clip_key("用 Herdr", {"Herdr": "赫德里"}))

    def test_command_voiceover_points_motion_use_at_cosyvoice_bridge(self):
        import tts_cosyvoice
        vo = tts_cosyvoice.command_voiceover("/venv/bin/python", ["zh"])
        self.assertEqual((vo["engine"], vo["command"][0], vo["command"][-1]), ("command", "/venv/bin/python", "--bridge"))


class TestExplainerCliTtsFallback(unittest.TestCase):
    def test_auto_mode_allows_missing_azure_key_and_uploads_kokoro(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo"
            out_dir = Path(tmp) / "out"
            proj.mkdir()
            (proj / "film.json").write_text(
                json.dumps({"languages": ["zh"], "shots": [{"id": "s1", "narration": "测试。"}]}),
                encoding="utf-8",
            )
            fake_cli = mock.MagicMock()
            fake_cli.ensure_session.return_value = True
            with mock.patch.dict("os.environ", {}, clear=True), \
                 mock.patch.object(run_explainer_cli, "ColabCLI", return_value=fake_cli), \
                 mock.patch.object(run_explainer_cli, "mint_drive_access_token", return_value="tok"), \
                 mock.patch.object(run_explainer_cli, "drive_cache_id_from_config", return_value="root-id"), \
                 mock.patch.object(sys, "argv", ["run_explainer_cli.py", str(proj), "--out", str(out_dir)]):
                run_explainer_cli.main()

            uploaded_scripts = [Path(c.args[2]).name for c in fake_cli.upload.call_args_list]
            self.assertIn("tts_kokoro.py", uploaded_scripts)
            # Local TTS restores its model from the Drive cache: one token for that, no Azure key.
            self.assertIn("drive_cache.py", uploaded_scripts)
            fake_cli.upload_secret.assert_called_once()
            self.assertIn(".colab-h3-models-", fake_cli.upload_secret.call_args.args[2])
            exec_code = fake_cli.run_detached.call_args.args[1]
            self.assertIn('"--tts", \'kokoro\'', exec_code)
            self.assertIn('"--tts-voice", \'zm_yunxi\'', exec_code)
            self.assertIn('"--drive-root", \'root-id\'', exec_code)

    def _film(self, say):
        return {"languages": ["zh"], "shots": [{"id": "s1", "narration": {"zh": {"say": say, "text": "字幕"}}}]}

    def test_auto_ignores_azure_key_and_uses_drive_models(self):
        self.assertEqual(run_explainer_cli.resolve_tts("auto", self._film("Owner 发出请求"), "key", "L4"), "cosyvoice")
        self.assertEqual(run_explainer_cli.resolve_tts("auto", self._film("纯中文旁白"), "key", None), "kokoro")

    def test_auto_with_english_and_gpu_uses_cosyvoice(self):
        self.assertEqual(run_explainer_cli.resolve_tts("auto", self._film("Owner 发出请求"), "", "L4"), "cosyvoice")

    def test_auto_with_english_and_no_gpu_errors_instead_of_falling_back_to_kokoro(self):
        with self.assertRaises(RuntimeError) as ctx:
            run_explainer_cli.resolve_tts("auto", self._film("Owner 发出请求"), "", None)
        self.assertIn("--tts cosyvoice", str(ctx.exception))
        self.assertIn("--tts kokoro", str(ctx.exception))

    def test_auto_pure_chinese_and_covered_acronyms_stay_on_kokoro(self):
        for say in ("纯中文旁白。", "通过 API 在 GPU 上占用 3 GB。"):
            self.assertEqual(run_explainer_cli.resolve_tts("auto", self._film(say), "", None), "kokoro")

    def test_auto_reads_text_when_say_is_missing(self):
        film = {"languages": ["zh"], "shots": [{"id": "s1", "narration": {"zh": {"text": "用 Codex"}}}]}
        self.assertEqual(run_explainer_cli.resolve_tts("auto", film, "", "L4"), "cosyvoice")

    def test_explicit_engines_ignore_the_auto_rule(self):
        film = self._film("Owner 发出请求")
        self.assertEqual(run_explainer_cli.resolve_tts("kokoro", film, "", None), "kokoro")
        self.assertEqual(run_explainer_cli.resolve_tts("cosyvoice", film, "", None), "cosyvoice")

    def test_azure_mode_still_requires_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo"
            out_dir = Path(tmp) / "out"
            proj.mkdir()
            (proj / "film.json").write_text(
                json.dumps({"languages": ["zh"], "shots": [{"id": "s1", "narration": "测试。"}]}),
                encoding="utf-8",
            )
            with mock.patch.dict("os.environ", {}, clear=True), \
                 mock.patch.object(run_explainer_cli, "ColabCLI"), \
                 mock.patch.object(sys, "argv", ["run_explainer_cli.py", str(proj), "--out", str(out_dir), "--tts", "azure"]):
                with self.assertRaises(RuntimeError):
                    run_explainer_cli.main()


class TestRenderExplainerTtsDispatch(unittest.TestCase):
    def test_read_azure_key_non_required_returns_empty(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(render_explainer.read_azure_key(required=False), "")


if __name__ == "__main__":
    unittest.main()


class TestRunDetachedPolling(unittest.TestCase):
    def test_hung_poll_counts_as_failure_and_recovers(self):
        import colab_bridge
        cli = colab_bridge.ColabCLI()
        calls = []

        def fake_run(args, *, check=True, capture=False, input_text=None, timeout=None):
            calls.append((list(args), timeout))
            probes = [c for c in calls if c[0][:1] == ["exec"]]
            if input_text and "JOBSTATE" in input_text and len(probes) == 2:
                raise subprocess.TimeoutExpired(args, timeout)
            return subprocess.CompletedProcess(args, 0, stdout="JOBSTATE=0\nJOBTAIL=done\n", stderr="")

        with mock.patch.object(cli, "upload"), mock.patch.object(cli, "run", side_effect=fake_run), \
             mock.patch.object(colab_bridge.time, "sleep"):
            cli.run_detached("s", "print(1)", "/content/x")

        execs = [c for c in calls if c[0][:1] == ["exec"]]
        self.assertGreaterEqual(len(execs), 3)  # launch, hung probe, successful probe
        for args, timeout in execs:
            self.assertNotIn("0", args[args.index("--timeout") + 1:args.index("--timeout") + 2])
            self.assertIsNotNone(timeout)

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import video_long


def fake_part(engine, values, out, timeout, url):
    stem = values["savepath"].rsplit("/", 1)[-1]
    return {"video": f"{stem}.mp4", "audio": f"{stem}.flac" if engine == "h3" else None, "frames": 141,
            "latents": [f"s/{stem}_video_1.latent [output]", f"s/{stem}_audio_1.latent [output]"]}


class VideoLong(unittest.TestCase):
    def run_story(self, story, out, *args):
        path = Path(out) / "story.json"
        path.write_text(json.dumps(story), encoding="utf-8")
        with mock.patch.object(video_long, "make_part", side_effect=fake_part) as made, mock.patch.object(video_long, "join", return_value=[]):
            video_long.main([str(path), "--out", out, *args])
        return [call.args[1] for call in made.call_args_list]

    def test_h3_parts_continue_from_the_previous_latents(self):
        story = {"name": "s", "vars": {"width": 864, "use_guide": True, "guide_video": "g.mp4"},
                 "parts": [{"prompt": "a"}, {"prompt": "b", "width": 640}, {"prompt": "c"}]}
        with tempfile.TemporaryDirectory() as out:
            first, second, third = self.run_story(story, out)
            self.assertNotIn("continue", first)
            self.assertEqual((second["prev_video_latent"], second["prev_audio_latent"]),
                             ("s/part001_video_1.latent [output]", "s/part001_audio_1.latent [output]"))
            self.assertEqual((second["width"], third["width"], third["seed"]), (640, 864, 3))
            self.assertEqual([p.get("guide_start") for p in (first, second, third)], [None, 141 - 39, 282 - 39])
            self.assertEqual(self.run_story(story, out), [], "finished parts are not made again")
            self.assertEqual([p["prompt"] for p in self.run_story(story, out, "--from", "2")], ["b", "c"])

    def test_wan_engines_use_their_own_continuation_input(self):
        story = {"name": "s", "parts": [{"prompt": "a"}, {"prompt": "b"}]}
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(self.run_story({**story, "engine": "svi"}, out)[1]["prev_latent"], "s/part001_video_1.latent [output]")
        with tempfile.TemporaryDirectory() as out:
            second = self.run_story({**story, "engine": "vace"}, out)[1]
            self.assertEqual((second["prev_video"], second["guide_start"]), ("part001.mp4", 141 - 17))


if __name__ == "__main__":
    unittest.main()

# Ask Once, the Team Answers (1:45, 1920x1080, no audio)

- `out/ask-once-the-team-answers.mp4` full video, with a chapter at each voice marker.
- `out/shot1.mp4` to `shot7.mp4` one clip per shot, for Clipchamp or CapCut.
- `out/voice_markers.csv` / `.srt` marker times: 0:00, 0:15, 0:30, 0:45, 1:00, 1:15, 1:30.
- Change text, [X] [Y] [N] [date], or screenshot paths in `content.js`, then run `python render.py` (about 2 minutes).
- Before publishing: shots 2 and 6 are drawn mock screens tagged REAL. Add real screenshots (`askImage`, `appImage`); in shot 6 set `flagXY` in `content.js` so the red circle sits on your Flag button. In shot 2 the typing animation is drawn over your screenshot, so use one with an empty chat area.
- The end card carries a CONCEPT tag (`endTag` in `content.js`, empty string removes it).

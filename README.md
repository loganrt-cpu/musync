# Musync

Skip, go back, and pause/play your music from your controller or keyboard while
you play, with a now-playing card drawn over the game, and listen in sync with
friends on other music services. It works with any full-screen or borderless
game on Windows, and doesn't modify games.

It was called RL Music Overlay up to version 2.1.

It works with YouTube Music, Spotify, SoundCloud and Apple Music, and
[ignores everything else](#what-counts-as-music). No login or API key is needed.

## Install

Download **Musync-Setup.exe** from the
[latest release](https://github.com/loganrt-cpu/musync/releases/latest) and run it.
Nothing else is needed, and it doesn't ask for administrator rights.

The installer isn't signed [yet](#code-signing-policy), so Windows may say it
"protected your PC". Check that you got it from this repo, then choose
**More info > Run anyway**. Where Smart App Control is on, it can block the
installer for the same reason, and it has no exceptions for single apps.

The first time it opens, the app asks you to accept its
[privacy policy](PRIVACY.md), and does nothing else until you do. It only asks
again if the policy changes.

Set your game's display mode to **Borderless**. In exclusive fullscreen the
buttons still work, but Windows may not draw the overlay over the game.

The app looks for a new version when it opens and installs it within a minute
or so, unless you're in a game or a party. One that comes out while it's open
installs at the next start, or when you click **Restart to update**. Turn this off on the Controls
page. Settings are kept in `%APPDATA%\Musync`.

To remove Musync, open **Settings > Apps > Installed apps** in Windows. It asks
whether to delete your settings too.

## Run from source

1. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/).
2. Double-click `run.bat`. The first run installs what it needs.
   To share the app, leave out `.venv`, `config.json` and `spotify_token.bin`;
   they belong to your PC.
3. Set your game's display mode to **Borderless**.

To run it by hand instead:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m musync
```

Closing the app window leaves the app in the system tray. Right-click the
tray icon to quit.

## Controls

| Action        | Xbox                     | PlayStation  | Keyboard |
| ------------- | ------------------------ | ------------ | -------- |
| Previous song | View + LB                | Share + L1   | F7       |
| Play / pause  | View + right stick click | Share + R3   | F8       |
| Skip song     | View + RB                | Share + R1   | F9       |
| Clear song    | not set                  | not set      | not set  |

Controller and keyboard binds are separate, and both work at the same time. To
change one, click it on the Controls page, hold any button, key or
combination, and let go. Esc cancels, and ✕ removes a bind, so you can use only
one device if you like. Triggers, the D-pad, paddles (where the controller
reports them) and mouse side buttons all work.

**The game also receives these presses.** The app only listens; it can't hide
input from the game. Pick binds that do nothing important in your own
in-game settings.

**Keyboard binds are ignored while you type** in a text box in another program,
in this app, or in the chat of a game it knows. Controller binds keep working.
Game chats are invisible to Windows, so the app goes by the default chat keys of
Rocket League, Minecraft, Counter-Strike 2, Roblox, League of Legends, VALORANT,
Overwatch and Dota 2, and after 30 seconds the binds work again regardless. In
other games, or with other chat keys, use function keys or combinations as
binds. In terminals, which are all text, keyboard binds never fire.

The app doesn't record your typing: it only asks Windows about the keys you
have bound and the chat keys above, plus all keys while you are recording a new
bind. In other programs it asks what kind of control is focused, never what's
in it.

### Clear song

If the app is stuck on the wrong thing, such as an old song, click
**Clear song** on the Home page or in the tray menu, or give it a bind. The app
forgets everything playing at that moment and picks up the next song that
starts. Pausing a cleared song and playing it again counts too.
Clearing doesn't stop your music, and the other buttons leave cleared songs
alone.

### What counts as music

Only YouTube Music, Spotify, SoundCloud and Apple Music. Anything else that
plays, such as a YouTube video, a stream or another music app, isn't shown, isn't shared with a
party, and isn't touched by your buttons.

Spotify means its Windows app, not its website. Apple Music can be either. For a browser, Windows doesn't
say which site is playing, so the [browser extension](#browser-extension) does.
Without it, a song only counts once its tab has been in front while it played,
and Apple Music's website isn't recognized at all.

A browser only reports one tab at a time, so while a video plays, music in
another tab of the same browser can't be controlled.

## Parties

Friends can listen together from one shared queue, each on their own music
service. Every app finds the same song on its own service and keeps it at the
same second.

1. One player opens the **Party** page, clicks **Create party** and shares the
   code.
2. The others paste the code and click **Join**.
3. Anyone can search for a song and click **Add**, or remove a song with ✕.

The party hears what the host's music app plays, and the queue lives in that
app: an added song goes right after the current one (and after songs the party
added before it), and a removed song is taken out again. The host's playlist
isn't interrupted and carries on after the queue. Skip, back and pause work on
the host's app too, and everyone follows.

- If nothing is loaded in the host's app, the first song starts straight away.
  If it's only paused, songs wait in its queue until the host presses play.
- If the host starts another playlist, the party's songs are added to it.
- Spotify doesn't let apps take songs out of its queue. So with a host on
  Spotify, Musync keeps the queue itself and hands over one song at a time,
  20 seconds before the current one ends, or when somebody presses skip in
  Musync. Skipping in Spotify itself goes to the playlist's next song first. A
  song removed in those last 20 seconds is skipped when it comes up.
- The queue holds 50 songs. Songs that haven't played when the party ends stay
  in the host's app.

Everyone who wants to hear the party, add songs by searching or host a queue
needs one service from this table. For the host it has to be the one they are
listening on. A host without one can still share what they are playing.

| Service       | What you need                                                      |
| ------------- | ------------------------------------------------------------------ |
| YouTube Music | The browser extension (below) and a tab with YouTube Music open         |
| SoundCloud    | The browser extension and a SoundCloud tab, signed in                   |
| Apple Music   | A subscription, the browser extension and a music.apple.com tab, signed in |
| Spotify       | Premium, a Client ID (below), and the Spotify app already open     |

Apple doesn't let other programs pick songs in its Windows app. As a host there you
can share what you play, but the queue needs the website.

The app never opens a music app, tab or window. If something needs to be open,
the Party page and the overlay say so. (Connecting Spotify opens its sign-in
page once, when you click **Connect**.)

By default everyone's skip, back and pause buttons control the party. The host
can turn that off; adding and removing songs is always open to everyone.

### Browser extension

Works in Chrome, Edge, Brave and other Chromium browsers, not Firefox.

The app offers to set this up when it opens, and there's an **Install
extension** button on the Connections page. Browsers don't let a program add an
extension by itself, so it opens your browser, copies what you need to paste,
and notices when the extension is there. By hand:

1. Open the browser's extensions page (`chrome://extensions`).
2. Turn on **Developer mode** and click **Load unpacked**.
3. Pick the `browser_extension` folder, next to `Musync.exe` or in this repo.
4. Open YouTube Music, SoundCloud or Apple Music and press play on anything once. Browsers
   block sound from tabs you haven't clicked in yet.

The extension can only touch those three sites, and only talks to this app on
your own PC.

Updates to Musync update the extension too, once the browser is fully closed and
opened again. If the browser turns it off because it can use a new site, turn
Musync Link back on at `chrome://extensions`.

### Spotify

1. At [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard),
   create an app with the Web API and the redirect URI
   `http://127.0.0.1:47832/callback`.
2. Paste its Client ID on the Connections page and click **Connect**.

Spotify limits such apps to five people, and the owner has to add each one
under **User Management**. A group can share one Client ID or each make their
own. The sign-in is stored encrypted in `spotify_token.bin`.

### Limits

- A song that isn't on your service can't play there; you'll be told, and you
  rejoin at the next song. Remixes, live versions and covers are not used as
  stand-ins.
- Different edits of a song (such as a video with an intro) will be offset.
- Ads on free accounts can't be skipped. You catch up when they end.
- Some players don't tell Windows their position. As host, the app then counts
  from when the song started and won't notice you seeking.
- YouTube Music and SoundCloud have no official way to do this, so the
  extension works the page itself. A site redesign can break it.

### Relay

Party messages are end-to-end encrypted with a key made from the party code, and
pass through a public MQTT relay, `broker.hivemq.com`. To use your own, set
`party_broker` in `config.json` for everyone. The
[privacy policy](PRIVACY.md) says what the relay and the others in a party can see.

## Settings

Everything is on the Controls, Overlay and Connections pages, and saved to
`config.json`. Updates keep them. A copy of the last good settings is in
`config.backup.json`, and is used if the first file goes missing or is damaged;
delete both to start over.

- **Show**: pop up on a song change or button press, or stay visible.
- **Preferred music app**: if you use more than one, type part of a player's name, such
  as `spotify` or `chrome`, to always control that one.
- **Only in games**: a game is any window that fills the screen without a title
  bar, except browsers. Turn this off to use the controls anywhere.
- **Game in a window**: type how a windowed game's title starts to count it too.
- **Position**: drag the card in the preview, or click **Move on my screen** and
  drag the real one. It snaps to edges and the middle.
- **Position for**: give a game its own position. Games appear in this list once
  you've opened them while the app is running; all others use the usual one.
  Games are told apart by their window titles.
- **Ignore keyboard binds while typing**: see [Controls](#controls).
- **Previous always goes back**: most players restart the current song when
  you press previous a few seconds in. With this on, the app presses it again.

## Anti-cheat

Many online games use anti-cheat software. This app doesn't inject into, hook,
or read the memory of any game, and never opens its process. It
uses a normal always-on-top window, reads the controller, bound keys and chat keys, reads the
focused window's title, type and size, and sends commands to your music player. It is not
endorsed by any game's makers, and nobody but them can guarantee how their
anti-cheat treats a third-party program.

## Troubleshooting

- **Overlay doesn't show in game**: use Borderless, then click **Move on
  my screen** on the Overlay page to check that it draws at all.
- **No controller found**: check that Windows sees it. If a PlayStation pad is
  managed by Steam or DS4Windows, it may appear as an Xbox controller, which is
  fine.
- **Buttons do nothing**: press the combo with the Controls page open. If the
  bind turns green, the controller works; check that music is playing and that
  the game window is focused.

## License

Copyright (C) 2026 loganrt-cpu

Musync is free software. You can use, share and change it under the
[GNU General Public License, version 3](LICENSE.txt). If you share it, changed or
not, it has to stay under that license and come with its source code. It comes
with no warranty.

It's built with [libraries that have their own licenses](licenses/README.md).
What it does with your information is in the [privacy policy](PRIVACY.md).

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io),
certificate by [SignPath Foundation](https://signpath.org). They have yet to
accept Musync, so releases up to now aren't signed.

- **What gets signed**: the installer, the app and its uninstaller, and only if
  GitHub built them from this repo. The libraries in the app stay as their makers
  published them.
- **Committers and reviewers**: [loganrt-cpu](https://github.com/loganrt-cpu)
- **Approvers**: [loganrt-cpu](https://github.com/loganrt-cpu), who has to approve
  each release before it's signed
- **Privacy**: the [privacy policy](PRIVACY.md) says what Musync sends over the
  internet. The installer shows it, and Musync does nothing until you accept it.

## Development

To release a new version, raise `__version__` in `musync/__init__.py`
and push to `main`. GitHub Actions tests it, builds the installer, tries
installing, updating and removing it, and publishes it. Installed copies pick
it up within about six hours. `packaging/build.ps1` builds it on your own PC,
if Inno Setup 6 is installed.

After adding a library, give it an exact version in `packaging/constraints.txt`, add it
to `packaging/collect_licenses.py` and run that. The build stops if the app has something
in it without a license text, or if a link to a library's source code is dead.

A release also stops if Smart App Control, which many Windows 11 PCs have on, would
block one of the libraries' files. It allows those that are signed or well known to
Microsoft, so an older version of a small library can be better than its newest.

Once SignPath has accepted Musync, it signs new versions before they're published.
The approver gets two e-mails per version, one for the app and one for the
installer made from it, and nothing is published until both are approved. For this,
SignPath needs a project named `musync`, with `packaging/signpath.xml` as its
artifact configuration, the policies `release-signing` and `test-signing`, and
GitHub as its trusted build system. The repo needs the variable
`SIGNPATH_ORGANIZATION_ID` and the secret `SIGNPATH_API_TOKEN`. To try it without
publishing anything, run the workflow by hand with **trial** on.

If the app starts sending or saving something new, `PRIVACY.md` has to say so.
Give it a new date then, also as `POLICY` in `about.py`, and everyone is asked to
accept it again.

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest
```

| File                 | Purpose                                      |
| -------------------- | -------------------------------------------- |
| `chords.py`          | Button names, combo detection and recording  |
| `controller.py`      | Background gamepad polling                   |
| `sdl.py`             | The few functions of SDL which that takes    |
| `media.py`           | Windows media session: song info, commands   |
| `sources.py`         | Which players and sites count as music       |
| `overlay.py`         | The now-playing card (PySide6)               |
| `updates.py`         | Downloads and installs new versions          |
| `blocked.py`         | Speaks up if Windows blocks a part of it     |
| `paths.py`           | Where settings and app files are             |
| `games.py`           | Names games by their window titles           |
| `covers.py`          | Downloads small covers for the queue         |
| `browsers.py`        | Finds and opens browsers for the setup       |
| `setup_dialog.py`    | Walks through adding the browser extension   |
| `about.py`           | Licenses, and the privacy policy to accept   |
| `placement.py`       | Overlay positions and snapping               |
| `theme.py`           | Look shared by the overlay and the app        |
| `typing_guard.py`    | Notices typing, so keyboard binds stay quiet |
| `main_window.py`     | The app's window and sidebar (PySide6)       |
| `pages.py`           | Home, Controls, Overlay and Connections      |
| `now_playing.py`     | Current song with cover, progress, buttons   |
| `icons.py`           | Vector icons and the app's logo              |
| `win32.py`           | Calls to Windows: focus, keys, encryption    |
| `party_panel.py`     | The Party page (PySide6)                     |
| `app.py`             | Wires it all together                        |

Parties live in `musync/party/`:

| File           | Purpose                                                  |
| -------------- | -------------------------------------------------------- |
| `matching.py`  | Finds the same recording on another service              |
| `protocol.py`  | Party codes, encryption, clock sync                      |
| `session.py`   | One party: members, host state, requests                 |
| `queue.py`     | The shared queue, kept in the host's own music app        |
| `steady.py`    | Steadies the host's song between two tracks              |
| `follower.py`  | Makes a player follow the host and corrects drift        |
| `browser.py`   | The music websites, through `browser_extension/`         |
| `spotify.py`   | Spotify's official Web API                               |
| `transport.py` | MQTT relay connection                                    |
| `engine.py`    | Background thread that connects all of this to the UI    |

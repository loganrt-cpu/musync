# Privacy policy

Last updated: December 26, 2026

This covers everything Musync does with your information. Musync has no accounts,
ads or tracking, and its maker, [loganrt-cpu](https://github.com/loganrt-cpu),
receives nothing about you. What it knows stays on your PC, except what it takes
to get updates and to listen with friends.

The first time you open Musync, it asks you to accept this policy, and does
nothing else until you do.

## On your PC

Musync works with these. None of it leaves your PC unless the next part says so.

- **What's playing**: Windows tells it the song, artist, cover and position.
  Anything not from YouTube Music, Spotify, SoundCloud or Apple Music is ignored.
- **Buttons and keys**: it checks your controller, the keys you picked and the
  usual chat keys of some games. It looks at other keys only while you set a
  bind. What you type is never recorded.
- **Open windows**: it reads their titles to spot music tabs and tell games
  apart, and checks whether you're in a game or a text box. It never reads what's
  in them.
- **Music sites**, if you add the browser extension: only on music.youtube.com,
  soundcloud.com and music.apple.com, it reads what's playing and what's next,
  and finds, plays and queues songs. It talks to Musync on your PC and to nothing
  else. To help you add it, Musync checks which browsers you have.

These are saved in `%APPDATA%\Musync`, and uninstalling asks whether to delete them:

- **Settings**: your binds, the overlay's look and position, the names of games
  with a position of their own, your party name, your Spotify Client ID, and the
  date of the policy you accepted.
- **Your Spotify sign-in**, if you connect it. Windows encrypts it for your
  account, and **Disconnect** deletes it. Musync never sees your password.
- **A log** of errors since Musync last started. It isn't sent anywhere.

## Over the internet

- **Updates**: Musync asks GitHub for a new version when it opens and every six
  hours, and downloads it from there. You can turn this off on the Controls page.
- **Parties**: while you're in one, the others see the name you picked, the songs
  and who added them, which service you listen on, whether you're in sync, and
  your Musync version. All of it is end-to-end encrypted with the party code.
  Anyone with the code can join and see it, so only share it with people you
  trust. Musync saves nothing from a party.
- **The party relay**: party messages pass through a public server,
  broker.hivemq.com, run by HiveMQ. It can't read them, but it sees your IP
  address, when messages are sent, how big they are, and which addresses are in
  the same party. HiveMQ doesn't intend it for private data, which is why
  everything is encrypted first. The others in the party don't see your address.
- **Your music service**: when you search or a party plays a song, Musync finds
  and plays it on your own service, which sees it like anything else you do
  there. With Spotify, this uses Spotify's official API, and only to find songs,
  see your devices and what's playing or queued, and control that.
- **Covers** of queued songs come from YouTube, Spotify, SoundCloud or Apple.

The music itself is never sent between people. Everyone plays it from their own
service.

These companies see your IP address, as any website does, and have their own
privacy policies:
[GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement),
[HiveMQ](https://www.hivemq.com/legal/privacy-policy/),
[Google, for YouTube](https://policies.google.com/privacy),
[Spotify](https://www.spotify.com/legal/privacy-policy/),
[SoundCloud](https://soundcloud.com/pages/privacy) and
[Apple](https://www.apple.com/legal/privacy/).

## Cookies

Musync uses no cookies and lets nobody place any through it. The music sites and
Spotify's sign-in page use their own in your browser, where you can block or
delete them.

## Questions and changes

Ask on [Musync's GitHub page](https://github.com/loganrt-cpu/musync/issues). It's
public, so leave out anything private. Musync's maker has no data about you, so
there's nothing to look up or delete on request. If this policy changes, the new
one comes with an update and you're asked to accept it.
[Earlier ones](https://github.com/loganrt-cpu/musync/commits/main/PRIVACY.md) stay
public.

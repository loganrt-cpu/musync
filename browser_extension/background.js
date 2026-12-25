// Lets Musync control a YouTube Music, SoundCloud or Apple Music tab you
// already have open. It only talks to the app on this PC, never opens tabs or windows,
// and never reads cookies, tokens or any other site.

const APP = "ws://127.0.0.1:47831";
const SITES = {
  ytmusic: "https://music.youtube.com/*",
  soundcloud: "https://soundcloud.com/*",
  applemusic: "https://music.apple.com/*",
};

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

// ---- Runs inside the page ------------------------------------------------
// Chrome copies each function's source into the tab, so they must be
// self-contained and written as "function" expressions, not methods.

const ytmusic = {
  // YouTube Music's own search, limited to songs.
  search: async function (query) {
    if (typeof ytcfg === "undefined") return { error: "YouTube Music is still loading" };
    const response = await fetch("/youtubei/v1/search?prettyPrint=false", {
      method: "POST",
      credentials: "omit",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        context: ytcfg.get("INNERTUBE_CONTEXT"),
        query,
        params: "EgWKAQIIAWoMEA4QChADEAQQCRAF",
      }),
    });
    if (!response.ok) return { error: `YouTube Music search failed (${response.status})` };
    const rows = [];
    (function walk(node) {
      if (!node || typeof node !== "object") return;
      if (node.musicResponsiveListItemRenderer) rows.push(node.musicResponsiveListItemRenderer);
      else Object.values(node).forEach(walk);
    })(await response.json());

    const songs = [];
    for (const row of rows) {
      const id = row.playlistItemData?.videoId;
      const columns = (row.flexColumns || []).map(
        (c) => c.musicResponsiveListItemFlexColumnRenderer?.text?.runs || [],
      );
      if (!id || columns.length < 2) continue;
      const pageType = (run) =>
        run.navigationEndpoint?.browseEndpoint?.browseEndpointContextSupportedConfigs
          ?.browseEndpointContextMusicConfig?.pageType;
      const artists = columns[1].filter((r) => pageType(r) === "MUSIC_PAGE_TYPE_ARTIST");
      const time = columns[1].map((r) => r.text).find((t) => /^\d+(:\d\d)+$/.test(t));
      songs.push({
        id,
        title: columns[0].map((r) => r.text).join(""),
        artist: (artists.length ? artists : columns[1].slice(0, 1)).map((r) => r.text).join(", "),
        duration: time ? time.split(":").reduce((sum, part) => sum * 60 + Number(part), 0) : 0,
      });
    }
    return { songs };
  },

  play: function (id, position) {
    const player = document.getElementById("movie_player");
    if (!player?.loadVideoById) return { error: "YouTube Music is still loading" };
    player.loadVideoById(id, position);
    return {};
  },

  control: function (action, position) {
    const player = document.getElementById("movie_player");
    if (!player?.seekTo) return { error: "YouTube Music is still loading" };
    if (action === "pause") player.pauseVideo();
    if (action === "resume") player.playVideo();
    if (action === "seek") player.seekTo(position, true);
    return {};
  },

  // Musync's songs in the page's own queue. Each carries a tag, so the same song
  // from the playlist is never mistaken for it. New ones go after the current
  // song and the party's earlier ones; the playlist carries on after them.
  queue: async function (action, tag, id) {
    const element = document.querySelector("ytmusic-player-queue");
    const read = () => element?.getState?.().queue;
    if (!read()?.items) return { error: "YouTube Music is still loading" };
    const song = (item) =>
      item?.playlistPanelVideoRenderer ||
      item?.playlistPanelVideoWrapperRenderer?.primaryRenderer?.playlistPanelVideoRenderer ||
      {};
    const songs = () => read().items.map(song);
    const has = (tag) => songs().some((s) => s.musync === tag);

    if (action === "remove") {
      const at = songs().findIndex((s, i) => s.musync === tag && i > read().selectedItemIndex);
      if (at > 0) element.dispatch({ type: "REMOVE_ITEM", payload: at });
    } else if (action === "add" && !has(tag)) {
      if (!songs().length) {
        // Nothing is loaded: open the song as if it had been clicked.
        if (document.getElementById("movie_player")?.getPlayerState?.() === 1) {
          return { error: "Waiting for the current song to end" };
        }
        const detail = { endpoint: { watchEndpoint: { videoId: id } } };
        document
          .querySelector("ytmusic-app")
          .dispatchEvent(new CustomEvent("yt-navigate", { bubbles: true, composed: true, detail }));
        for (let tries = 0; tries < 40 && !songs().length; tries++) {
          await new Promise((done) => setTimeout(done, 200));
        }
        const opened = songs()[read().selectedItemIndex];
        if (!opened) return { error: "YouTube Music didn't open the song" };
        opened.musync = tag;
      } else {
        const response = await fetch("/youtubei/v1/music/get_queue?prettyPrint=false", {
          method: "POST",
          credentials: "omit",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ context: ytcfg.get("INNERTUBE_CONTEXT"), videoIds: [id] }),
        });
        if (!response.ok) return { error: `YouTube Music didn't add the song (${response.status})` };
        const item = (await response.json()).queueDatas?.[0]?.content;
        if (!song(item).videoId) return { unavailable: true };
        song(item).musync = tag;
        const queue = read();
        let index = queue.selectedItemIndex + 1;
        while (song(queue.items[index]).musync) index++;
        element.dispatch({
          type: "ADD_ITEMS",
          payload: {
            nextQueueItemId: queue.nextQueueItemId,
            index,
            items: [item],
            shuffleEnabled: false,
            shouldAssignIds: true,
          },
        });
        if (!has(tag)) return { error: "YouTube Music didn't add the song" };
      }
    }

    const now = songs();
    if (!now.length) return { loading: true };
    const at = read().selectedItemIndex;
    const result = {
      current: now[at]?.musync || "",
      upcoming: now.slice(at + 1).flatMap((s) => s.musync || []),
    };
    if (action === "list") {
      // Another playlist was started if the songs that aren't ours changed.
      const others = now.flatMap((s) => (s.musync ? [] : s.videoId)).join();
      result.replaced = window.__musyncOthers !== others;
      window.__musyncOthers = others;
    }
    return result;
  },

  state: function () {
    const player = document.getElementById("movie_player");
    const video = player?.getVideoData?.();
    if (!video?.video_id) return { state: null };
    const code = player.getPlayerState();
    return {
      state: {
        id: video.video_id,
        title: video.title,
        artist: video.author,
        duration: player.getDuration() || 0,
        position: player.getCurrentTime() || 0,
        playing: code === 1 || code === 3, // playing or buffering
        ad: player.getPresentingPlayerType?.() === 2,
        reported: navigator.mediaSession?.metadata?.title,
      },
    };
  },
};

const soundcloud = {
  // Moves within the site without reloading, so music isn't interrupted.
  // What's on screen now is marked, so we can tell when it has been replaced.
  goto: function (path) {
    if (location.pathname === path && document.querySelector(".fullHero:not([data-rlmo-old])")) {
      return {}; // already there, and the page won't redraw
    }
    document
      .querySelectorAll(".searchItem, .fullHero")
      .forEach((element) => (element.dataset.rlmoOld = "1"));
    history.pushState(null, "", path);
    window.dispatchEvent(new PopStateEvent("popstate", { state: null }));
    return {};
  },

  results: function () {
    const songs = [];
    for (const item of document.querySelectorAll(".searchItem:not([data-rlmo-old])")) {
      const link = item.querySelector("a.soundTitle__title");
      const path = link?.getAttribute("href")?.split("?")[0];
      if (!path || path.includes("/sets/")) continue;
      const length = Number(item.querySelector("[aria-valuemax]")?.getAttribute("aria-valuemax"));
      songs.push({
        id: path,
        title: link.textContent.trim(),
        artist: item.querySelector(".soundTitle__username")?.textContent.trim() || "",
        duration: length > 0 ? length / 1000 : 0,
        // Only filled in for results that are on screen
        cover: item
          .querySelector(".sc-artwork[style*='background-image']")
          ?.style.backgroundImage.match(/https:[^"')]+/)?.[0],
      });
    }
    return { songs, empty: !!document.querySelector(".searchList__empty, .search__empty") };
  },

  pressPlay: function (path) {
    const button = document.querySelector(".fullHero:not([data-rlmo-old]) .sc-button-play");
    if (!button || location.pathname !== path) return { waiting: true };
    const current = document
      .querySelector(".playbackSoundBadge__titleLink")
      ?.getAttribute("href")
      ?.split("?")[0];
    const playing = document.querySelector(".playControl")?.classList.contains("playing");
    if (!(playing && current === path)) button.click();
    return {};
  },

  control: function (action, position) {
    const button = document.querySelector(".playControls .playControl");
    if (!button) return { error: "SoundCloud is still loading" };
    const playing = button.classList.contains("playing");
    if (action === "pause" && playing) button.click();
    if (action === "resume" && !playing) button.click();
    if (action === "seek") {
      const bar = document.querySelector(".playbackTimeline__progressWrapper");
      const length = Number(bar?.getAttribute("aria-valuemax"));
      if (!length) return { waiting: true };
      const box = bar.getBoundingClientRect();
      const at = {
        bubbles: true,
        cancelable: true,
        view: window,
        button: 0,
        clientX: box.left + box.width * Math.min(1, position / length),
        clientY: box.top + box.height / 2,
      };
      for (const type of ["mousemove", "mousedown", "mouseup"]) {
        bar.dispatchEvent(new MouseEvent(type, at));
      }
    }
    return {};
  },

  // The same for SoundCloud's "Next up", through the page's own play manager.
  queue: async function (action, tag, id) {
    let manager = window.__musyncManager;
    if (!manager) {
      let load;
      const name = "musync" + Date.now();
      window.webpackJsonp?.push([[name], { [name]: (_m, _e, require) => (load = require) }, [[name]]]);
      manager = Object.values(load?.c || {})
        .map((module) => module.exports)
        .find((e) => e?.injectExplicitQueueItem && e.removeItem && e.getQueue);
      if (!manager) return { error: "SoundCloud is still loading" };
      window.__musyncManager = manager;
    }
    const items = () => manager.getQueue()?.models || [];
    const path = (item) => new URL(item.sound.get("permalink_url")).pathname;
    const place = () => items().indexOf(manager.getCurrentQueueItem());

    if (action === "remove") {
      const item = items().find((item, i) => item.musync === tag && i > place());
      if (item) manager.removeItem(item);
    } else if (action === "add" && !items().some((item) => item.musync === tag)) {
      const empty = !items().length;
      const before = new Set(items());
      const button = [...document.querySelectorAll(".searchItem:not([data-rlmo-old])")]
        .find((e) => e.querySelector("a.soundTitle__title")?.getAttribute("href")?.split("?")[0] === id)
        ?.querySelector(".playButton");
      if (!button) return { error: "SoundCloud didn't show the song" };
      // Shift-click is SoundCloud's own shortcut for "Add to Next up".
      button.dispatchEvent(
        new MouseEvent("click", { shiftKey: true, bubbles: true, cancelable: true, view: window }),
      );
      let added;
      for (let tries = 0; tries < 20 && !added; tries++) {
        await new Promise((done) => setTimeout(done, 100));
        added = items().find((item) => !before.has(item) && item.explicit && path(item) === id);
      }
      if (!added) return { unavailable: true }; // blocked here, or for subscribers only
      added.musync = tag;
      if (empty) manager.playCurrent();
    }

    const now = items();
    if (!now.length) return { loading: true };
    const result = {
      current: now[place()]?.musync || "",
      upcoming: now.slice(place() + 1).flatMap((item) => item.musync || []),
    };
    if (action === "list") {
      const others = now.flatMap((item) => (item.musync ? [] : path(item))).join();
      result.replaced = window.__musyncOthers !== others;
      window.__musyncOthers = others;
    }
    return result;
  },

  state: function () {
    const badge = document.querySelector(".playbackSoundBadge__titleLink");
    const bar = document.querySelector(".playbackTimeline__progressWrapper");
    if (document.querySelector(".auth-modal")) {
      return { error: "Sign in to SoundCloud in your browser, then close its sign-in box" };
    }
    if (!badge || !bar) return { state: null };
    const playing = !!document.querySelector(".playControl")?.classList.contains("playing");
    const seconds = Number(bar.getAttribute("aria-valuenow")) || 0;

    // The page only shows whole seconds. Note when each one starts, so we can
    // tell how far into the current second we are.
    let watch = window.__rlMusicOverlay;
    if (!watch || watch.bar !== bar) {
      watch?.observer.disconnect();
      watch = window.__rlMusicOverlay = { bar, at: performance.now() - 500 };
      watch.observer = new MutationObserver(() => (watch.at = performance.now()));
      watch.observer.observe(bar, { attributes: true, attributeFilter: ["aria-valuenow"] });
    }
    const part = playing ? Math.min(1, (performance.now() - watch.at) / 1000) : 0;
    return {
      state: {
        id: badge.getAttribute("href").split("?")[0],
        title: badge.title,
        artist: document.querySelector(".playbackSoundBadge__lightLink")?.title || "",
        duration: Number(bar.getAttribute("aria-valuemax")) || 0,
        position: seconds + part,
        playing,
        ad: false,
        reported: navigator.mediaSession?.metadata?.title,
      },
    };
  },
};

// The site is built on MusicKit, Apple's own player for web pages.
const applemusic = {
  search: async function (query) {
    const music = window.MusicKit?.getInstance?.();
    if (!music) return { error: "Apple Music is still loading" };
    const path = `/v1/catalog/${music.storefrontId || "us"}/search`;
    const answer = await music.api.music(path, { term: query, types: "songs", limit: 10 });
    const songs = (answer.data?.results?.songs?.data || []).filter((s) => s.attributes?.playParams);
    return {
      songs: songs.map(({ id, attributes }) => ({
        id,
        title: attributes.name,
        artist: attributes.artistName,
        duration: (attributes.durationInMillis || 0) / 1000,
        cover: attributes.artwork?.url
          .replace("{w}", 120)
          .replace("{h}", 120)
          .replace("{c}", "bb")
          .replace("{f}", "jpg"),
      })),
    };
  },

  play: async function (id, position) {
    const music = window.MusicKit?.getInstance?.();
    if (!music) return { error: "Apple Music is still loading" };
    if (!music.isAuthorized) return { error: "Sign in to Apple Music in your browser" };
    // It may wait for as long as the browser holds back the sound.
    const soon = (work) => Promise.race([work, new Promise((done) => setTimeout(done, 6000))]);
    try {
      await soon(music.setQueue({ songs: [id], startTime: position, startPlaying: true }));
    } catch (error) {
      // Browsers refuse sound before the first click in a tab. The app notices.
      if (error?.name !== "NotAllowedError") return { error: `Apple Music: ${error?.message}` };
    }
    const full = (music.nowPlayingItem?.attributes?.durationInMillis || 0) / 1000;
    if (music.currentPlaybackDuration && full - music.currentPlaybackDuration > 12) {
      music.stop();
      return { error: "Apple Music only plays previews without a subscription" };
    }
    return {};
  },

  control: function (action, position) {
    const music = window.MusicKit?.getInstance?.();
    if (!music) return { error: "Apple Music is still loading" };
    const ignore = () => {}; // whether it worked shows in the state
    if (action === "pause") Promise.resolve(music.pause()).catch(ignore);
    if (action === "resume") Promise.resolve(music.play()).catch(ignore);
    if (action === "seek") Promise.resolve(music.seekToTime(position)).catch(ignore);
    return {};
  },

  queue: async function (action, tag, id) {
    const music = window.MusicKit?.getInstance?.();
    if (!music?.queue) return { error: "Apple Music is still loading" };
    const items = () => music.queue.items;
    const place = () => music.queue.position;

    if (action === "remove") {
      const at = items().findIndex((item, i) => item.musync === tag && i > place());
      if (at > 0) music.queue.splice(at, 1);
    } else if (action === "add" && !items().some((item) => item.musync === tag)) {
      const before = new Set(items());
      let index = place() + 1;
      while (items()[index]?.musync) index++;
      const soon = (work) => Promise.race([work, new Promise((done) => setTimeout(done, 6000))]);
      try {
        if (before.size) await soon(music.playAt(index, { songs: [id] }));
        else await soon(music.setQueue({ songs: [id], startPlaying: true }));
      } catch (error) {
        const reason = `${error?.errorCode} ${error?.name}`;
        if (/NOT_FOUND|UNAVAILABLE|RESTRICTED|UNSUPPORTED/.test(reason)) return { unavailable: true };
        if (error?.name !== "NotAllowedError") return { error: `Apple Music: ${error?.message}` };
      }
      const added = items().find((item) => !before.has(item));
      if (!added) return { error: "Apple Music didn't add the song" };
      added.musync = tag;
      // Its queue had run out, so nothing would start the new song.
      if (before.size && !music.nowPlayingItem) {
        Promise.resolve(music.changeToMediaAtIndex(items().indexOf(added))).catch(() => {});
      }
    }

    const now = items();
    if (!now.length) return { loading: true };
    const result = {
      current: now[place()]?.musync || "",
      upcoming: now.slice(place() + 1).flatMap((item) => item.musync || []),
    };
    if (action === "list") {
      const others = now.flatMap((item) => (item.musync ? [] : item.id)).join();
      result.replaced = window.__musyncOthers !== others;
      window.__musyncOthers = others;
    }
    return result;
  },

  state: function () {
    const music = window.MusicKit?.getInstance?.();
    const item = music?.nowPlayingItem;
    if (!item) return { state: null };
    const states = window.MusicKit.PlaybackStates;
    const busy = [states.playing, states.loading, states.seeking, states.waiting, states.stalled];
    return {
      state: {
        id: item.id,
        title: item.attributes?.name || "",
        artist: item.attributes?.artistName || "",
        duration: music.currentPlaybackDuration || 0,
        position: music.currentPlaybackTime || 0,
        playing: busy.includes(music.playbackState),
        ad: false,
        reported: navigator.mediaSession?.metadata?.title,
      },
    };
  },
};

// ---- Runs in the extension -----------------------------------------------

async function findTab(site) {
  const tabs = await chrome.tabs.query({ url: SITES[site], discarded: false });
  tabs.sort((a, b) => b.audible - a.audible || (b.lastAccessed || 0) - (a.lastAccessed || 0));
  return tabs[0];
}

async function inPage(site, func, ...args) {
  const tab = await findTab(site);
  if (!tab) throw new Error("tab closed");
  const [frame] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    world: "MAIN",
    func,
    args,
  });
  const result = frame?.result;
  if (!result) throw new Error("The page didn't answer");
  if (result.error) throw new Error(result.error);
  return result;
}

async function until(check, timeout) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const result = await check();
    if (result) return result;
    await sleep(250);
  }
  return null;
}

const commands = {
  ytmusic: {
    search: (a) => inPage("ytmusic", ytmusic.search, a.query),
    play: (a) => inPage("ytmusic", ytmusic.play, a.id, a.position),
    control: (a) => inPage("ytmusic", ytmusic.control, a.action, a.position ?? 0),
    state: () => inPage("ytmusic", ytmusic.state),
    queue: (a) => inPage("ytmusic", ytmusic.queue, a.action, a.tag ?? "", a.id ?? ""),
  },
  soundcloud: {
    async search(a) {
      await inPage("soundcloud", soundcloud.goto, "/search/sounds?q=" + encodeURIComponent(a.query));
      const found = await until(async () => {
        const result = await inPage("soundcloud", soundcloud.results);
        return (result.songs.length || result.empty) && result;
      }, 7000);
      return found || { songs: [] };
    },
    async play(a) {
      const started = Date.now();
      if (!/^\/[^/]+\/[^/]+/.test(a.id)) throw new Error("Bad song address");
      await inPage("soundcloud", soundcloud.goto, a.id);
      const pressed = await until(
        async () => !(await inPage("soundcloud", soundcloud.pressPlay, a.id)).waiting,
        7000,
      );
      if (!pressed) throw new Error("SoundCloud didn't open the song");
      const ready = await until(async () => {
        const { state } = await inPage("soundcloud", soundcloud.state);
        return state?.id === a.id && state.playing && state.duration;
      }, 6000);
      const position = a.position + (Date.now() - started) / 1000;
      if (ready && position > 1.5) {
        await inPage("soundcloud", soundcloud.control, "seek", position);
      }
      return {};
    },
    control: (a) => inPage("soundcloud", soundcloud.control, a.action, a.position ?? 0),
    state: () => inPage("soundcloud", soundcloud.state),
    queue: (a) => inPage("soundcloud", soundcloud.queue, a.action, a.tag ?? "", a.id ?? ""),
  },
  applemusic: {
    search: (a) => inPage("applemusic", applemusic.search, a.query),
    play: (a) => inPage("applemusic", applemusic.play, a.id, a.position),
    control: (a) => inPage("applemusic", applemusic.control, a.action, a.position ?? 0),
    state: () => inPage("applemusic", applemusic.state),
    queue: (a) => inPage("applemusic", applemusic.queue, a.action, a.tag ?? "", a.id ?? ""),
  },
};

let socket = null;

function send(message) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
}

async function reportTabs() {
  const sites = [];
  for (const site of Object.keys(SITES)) if (await findTab(site)) sites.push(site);
  send({ event: "tabs", sites });
}

function connect() {
  if (socket && socket.readyState <= WebSocket.OPEN) return;
  socket = new WebSocket(APP);
  socket.onopen = reportTabs;
  socket.onclose = () => setTimeout(connect, 5000);
  socket.onmessage = async ({ data }) => {
    const { id, site, command, args } = JSON.parse(data);
    try {
      send({ id, result: await commands[site][command](args) });
    } catch (error) {
      send({ id, error: String(error?.message || error) });
    }
  };
}

// Chrome stops idle extensions after 30 s; traffic on the socket keeps this
// one alive, and the alarm brings it back if it was stopped.
setInterval(reportTabs, 15000);
chrome.alarms.create("connect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
chrome.tabs.onUpdated.addListener((_id, change) => change.status === "complete" && reportTabs());
chrome.tabs.onRemoved.addListener(reportTabs);
connect();

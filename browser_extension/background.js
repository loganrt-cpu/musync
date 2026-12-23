// Lets Musync control a YouTube Music or SoundCloud tab you already
// have open. It only talks to the app on this PC, never opens tabs or windows,
// and never reads cookies, tokens or any other site.

const APP = "ws://127.0.0.1:47831";
const SITES = {
  ytmusic: "https://music.youtube.com/*",
  soundcloud: "https://soundcloud.com/*",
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

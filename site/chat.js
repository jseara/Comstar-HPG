// HPG terminal stage machine: boot -> select -> animation -> intro -> choice -> response -> done.
// All text comes from window.CHAT_CONTENT, set by content.js.
(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);

  const DEFAULTS = {
    title: "HPG TERMINAL",
    sender: "HPG RELAY",
    acceptLabel: "ACCEPT",
    declineLabel: "DECLINE",
  };

  // 20 ms per character is 50 characters per second, comfortably above 300 baud.
  const CHAR_MS = 20;
  const PAUSE_MS = 800;
  const REDUCED_ANIMATION_MS = 800;
  // The boot's in and out lengths must match the boot-in and boot-out keyframes in style.css.
  // The hold between them grows with the boot line so it can be read.
  const BOOT_IN_MS = 1150;
  const BOOT_OUT_MS = 1080;
  const BOOT_HOLD_MS = 1300;
  const BOOT_HOLD_PER_CHAR_MS = 60;
  const BOOT_HOLD_LIMIT_MS = 5000;
  const BOOT_LOAD_LIMIT_MS = 1500;
  // Transcription: how long a message holds as Japanese before it turns into English, the
  // chance each character of it changes on a tick, so the gibberish shimmers at about four
  // changes a second instead of strobing, and the share of hiragana among the kanji. Real
  // Japanese has more kana than that; this keeps it mostly kanji but still reading as Japanese.
  const TRANSCRIBE_HOLD_MS = 600;
  const SCRAMBLE_CHANCE = 0.08;
  const HIRAGANA_SHARE = 0.25;
  // Common kanji taught in the first school years, so every system font with Japanese has
  // them. Picked at random they read as gibberish.
  const KANJI = Array.from("右雨円王音下火花貝学気九休玉金空月犬見五口校左山子四糸字耳七車手出女"
    + "小上森水正生青夕石赤千川先早草足村大男竹中虫町天田土日年白百文木本名目立力林六引羽雲園遠何"
    + "科夏家歌画回会海絵外角楽活間丸岩顔汽記帰弓牛魚京強教近兄形計元言原戸古午後語工公広交光考行"
    + "高黄合谷国黒今才細作算止市矢姉思紙寺自時室社弱首秋週春書少場色食心新親図数西声星晴切雪船線"
    + "前組走多太体台地池知茶昼長鳥朝直通弟店点電刀冬当東答頭同道読内南肉馬売買麦半番父風分聞米歩"
    + "母方北毎妹万明鳴毛門夜野友用曜来里理話");
  // The hiragana that sit between kanji most in real text: particles and verb endings.
  const HIRAGANA = Array.from("のにはをがでとたてしいるかなれりもくっうすまよあ");
  // Punctuation that ends an English clause shows as its Japanese counterpart in the same place.
  const MARKS = { ".": "。", ",": "、", ";": "、", ":": "、", "!": "！", "?": "？" };
  const pick = (list) => list[Math.floor(Math.random() * list.length)];
  const scramble = () => pick(Math.random() < HIRAGANA_SHARE ? HIRAGANA : KANJI);

  const SCREENS = {
    boot: "boot-screen",
    select: "select-screen",
    animation: "animation-screen",
    intro: "chat-screen",
    choice: "chat-screen",
    response: "chat-screen",
    done: "chat-screen",
    error: "error-screen",
  };

  const SKIP_EVENTS = ["keydown", "pointerdown", "click"];

  const pad = (number) => String(number).padStart(2, "0");

  const make = (tag, className, text = "") => {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
  };

  const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Animations play between confirming a name and the chat. Each one gets
  // { output, name, reduced, done }: it draws into the output element, calls done()
  // when it has finished, and returns a function that stops its timers. Any key,
  // click or tap ends it early. Add a new entry here and assign it to a user in
  // content.js with animation: "<entry name>".
  const ANIMATIONS = {
    uplink: ({ output, name, reduced, done }) => {
      const FILL_MS = 4000;
      const HOLD_MS = 600;
      const CELLS = 20;
      const steps = [
        "WAKING HPG CORE",
        "CHARGING EMITTER ARRAY",
        "LOCKING KF CARRIER",
        "ROUTING VIA RELAY 0417",
        `AUTH ${name}`,
        "UNSEALING TRAFFIC",
        "UPLINK ESTABLISHED",
      ];

      const rows = steps.map((label) => {
        const row = make("div", "uplink-row");
        const status = make("span", "uplink-status");
        row.append(make("span", "uplink-label", label), make("span", "uplink-leader"), status);
        return { row, status };
      });
      const bar = make("div", "uplink-bar");
      const carrier = make("div", "uplink-carrier");
      output.append(...rows.map(({ row }) => row), bar, carrier);

      const hex = () => Math.floor(Math.random() * 256).toString(16).toUpperCase().padStart(2, "0");

      const draw = (progress) => {
        const shown = Math.min(rows.length, Math.floor(progress * rows.length) + 1);
        rows.forEach(({ row, status }, index) => {
          row.hidden = index >= shown;
          status.textContent = index < shown - 1 || progress >= 1 ? "OK" : "...";
        });
        const filled = Math.round(progress * CELLS);
        const percent = String(Math.round(progress * 100)).padStart(3, " ");
        bar.textContent = `[${"█".repeat(filled)}${"░".repeat(CELLS - filled)}] ${percent}%`;
        carrier.textContent = `CARRIER ${hex()}:${hex()}:${hex()}:${hex()}`;
      };

      if (reduced) {
        draw(1);
        const timer = setTimeout(done, REDUCED_ANIMATION_MS);
        return () => clearTimeout(timer);
      }

      // Progress comes from elapsed time, so a throttled or fast-forwarded timer still ends on time.
      const started = performance.now();
      draw(0);
      const timer = setInterval(() => {
        const elapsed = performance.now() - started;
        draw(Math.min(1, elapsed / FILL_MS));
        if (elapsed >= FILL_MS + HOLD_MS) done();
      }, 100);
      return () => clearInterval(timer);
    },
  };

  const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
  const isText = (value) => typeof value === "string" && value.length > 0;
  // Spreading turns holes in a sparse array into undefined, so they fail the check.
  const isTextList = (value) => Array.isArray(value) && [...value].every(isText);
  // A path inside site/: no scheme and no leading slash, so it works from disk and under a subpath.
  const isRelativePath = (value) => isText(value) && !/^[a-z][a-z0-9+.-]*:/i.test(value) && !/^[\\/]/.test(value);

  // Returns a description of the first problem found, or "" when the content is usable.
  const validate = (content) => {
    if (!isObject(content)) return "CHAT_CONTENT is missing or is not an object.";
    for (const field of Object.keys(DEFAULTS)) {
      if (content[field] !== undefined && !isText(content[field])) {
        return `${field} must be a non-empty string.`;
      }
    }
    if (content.bootLines !== undefined && !isTextList(content.bootLines)) {
      return "bootLines must be an array of non-empty strings.";
    }
    if (!Array.isArray(content.users) || content.users.length === 0) {
      return "users must be a non-empty array.";
    }
    const seen = new Set();
    for (const [index, user] of [...content.users].entries()) {
      const at = `users[${index}]`;
      if (!isObject(user)) return `${at} must be an object.`;
      for (const field of ["id", "name"]) {
        if (!isText(user[field])) return `${at}.${field} must be a non-empty string.`;
      }
      for (const field of ["intro", "accept", "decline"]) {
        if (!isTextList(user[field])) return `${at}.${field} must be an array of non-empty strings.`;
      }
      if (seen.has(user.id)) return `${at}.id repeats an earlier id: "${user.id}".`;
      seen.add(user.id);
      const animation = user.animation;
      if (animation !== undefined && !(typeof animation === "string" && Object.hasOwn(ANIMATIONS, animation))) {
        return `${at}.animation names no registered animation: "${String(animation)}".`;
      }
      if (user.icon !== undefined && !isRelativePath(user.icon)) {
        return `${at}.icon must be a path inside site/, such as "icons/serpent-shield-crt.webp".`;
      }
      if (user.transcribe !== undefined && typeof user.transcribe !== "boolean") {
        return `${at}.transcribe must be true or false.`;
      }
    }
    return "";
  };

  const stageOf = () => document.body.dataset.stage;

  const setStage = (stage) => {
    for (const screen of document.querySelectorAll(".screen")) {
      screen.hidden = screen.id !== SCREENS[stage];
    }
    document.body.dataset.stage = stage;
  };

  const clock = () => {
    const now = new Date();
    return `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
  };

  // The ComStar logo opens out of a beam, holds with a boot line picked at random under it,
  // then collapses like a tube switching off, and onDone shows the select screen. Any key, click
  // or tap skips it. It waits for the logo to load so the flicker is not spent on an empty
  // screen, but never for long. body[data-boot] names the phase the CSS animates.
  const boot = (lines, onDone) => {
    const line = lines.length > 0 ? lines[Math.floor(Math.random() * lines.length)] : "";
    $("#boot-line").textContent = line;
    $("#boot-line").hidden = line === "";
    const hold = line === "" ? BOOT_HOLD_MS
      : Math.min(BOOT_HOLD_LIMIT_MS, Math.max(BOOT_HOLD_MS, 1000 + line.length * BOOT_HOLD_PER_CHAR_MS));

    let timer = null;
    let finished = false;
    const after = (ms, next) => {
      timer = setTimeout(next, ms);
    };
    const phase = (name) => {
      document.body.dataset.boot = name;
    };
    const finish = (event) => {
      if (event?.repeat || finished) return;
      finished = true;
      clearTimeout(timer);
      for (const type of SKIP_EVENTS) document.removeEventListener(type, finish);
      delete document.body.dataset.boot;
      onDone();
    };
    for (const type of SKIP_EVENTS) document.addEventListener(type, finish);
    after(BOOT_LOAD_LIMIT_MS, finish);
    // A font that fails to load only falls back; the logo is what the boot cannot do without.
    const ready = [$("#boot-logo").decode()];
    if (line !== "") ready.push(document.fonts.load('16px "BattleTech Old Style"', line).catch(() => []));
    Promise.all(ready).then(() => {
      if (finished) return;
      clearTimeout(timer);
      // Reduced motion skips the flicker in and out but keeps the hold, so the line is read.
      if (reducedMotion()) {
        phase("hold");
        after(hold, finish);
        return;
      }
      phase("in");
      after(BOOT_IN_MS, () => {
        phase("hold");
        after(hold, () => {
          phase("out");
          after(BOOT_OUT_MS, finish);
        });
      });
    }, () => finish());
  };

  const run = (content) => {
    const labels = {};
    for (const [field, fallback] of Object.entries(DEFAULTS)) labels[field] = content[field] ?? fallback;

    const select = $("#user-select");
    const confirmButton = $("#user-confirm");
    const log = $("#chat-log");
    const choices = $("#choices");
    const accept = $("#choice-accept");
    const decline = $("#choice-decline");
    let visitor = null;

    document.title = labels.title;
    $("#site-title").textContent = labels.title;
    accept.textContent = labels.acceptLabel;
    decline.textContent = labels.declineLabel;

    const scrollLog = () => {
      log.scrollTop = log.scrollHeight;
    };

    const post = (node) => {
      log.append(node);
      scrollLog();
    };

    const buildMessage = (from, sender, text) => {
      const message = make("div", "message");
      message.dataset.from = from;
      const meta = make("div", "meta");
      meta.append(make("span", "sender", sender), make("span", "stamp", clock()));
      const body = make("div", "body");
      const output = make("span", "text", text);
      body.append(output);
      message.append(meta, body);
      return { message, body, output };
    };

    // Lays scrambled Japanese over the room the rest of a message will take. The English still
    // to come sits in .pending, laid out but unseen, so the message has its full size from the
    // start and never changes height. Over each line of it goes a solid run of kanji and kana,
    // as long as the English on that line, on a grid of whole characters from the left edge, so
    // each one stays put until the English reaches it. Punctuation that ends an English clause
    // shows as 。 or 、 where it is. draw(count) redraws with the first count characters done.
    const transcriber = (body, characters) => {
      const pending = make("span", "pending", characters.join(""));
      const cipher = make("div", "cipher");
      cipher.lang = "ja";
      pending.setAttribute("aria-hidden", "true");
      cipher.setAttribute("aria-hidden", "true");
      body.append(pending, cipher);
      // Where each character starts in the string, for ranges over the pending text.
      const offsets = [0];
      characters.forEach((character, index) => offsets.push(offsets[index] + character.length));
      const marks = characters.flatMap((character, index) => {
        const next = characters[index + 1];
        return MARKS[character] && (next === undefined || /\s/.test(next)) ? [index] : [];
      });
      // A character for each column of each line, kept between draws so the grid holds still.
      const grid = new Map();
      let width = 0;

      const draw = (count) => {
        pending.textContent = characters.slice(count).join("");
        const text = pending.firstChild;
        if (!text) {
          cipher.replaceChildren();
          return;
        }
        // Every character of a Japanese font is an em wide, but measure rather than assume.
        if (!width) {
          const probe = make("span", "cipher-line", KANJI.join("") + HIRAGANA.join("") + "。、！？");
          cipher.append(probe);
          width = probe.getBoundingClientRect().width / Array.from(probe.textContent).length;
          probe.remove();
        }
        const origin = cipher.getBoundingClientRect();
        const leading = parseFloat(getComputedStyle(pending).lineHeight);
        const columns = Math.floor(origin.width / width);
        const rowOf = (rect) => Math.floor((rect.top + rect.height / 2 - origin.top) / leading);
        const placed = new Map();
        for (const index of marks) {
          if (index < count) continue;
          const range = document.createRange();
          range.setStart(text, offsets[index] - offsets[count]);
          range.setEnd(text, offsets[index + 1] - offsets[count]);
          const rect = range.getBoundingClientRect();
          const column = Math.floor((rect.left + rect.width / 2 - origin.left) / width);
          placed.set(rowOf(rect), [...(placed.get(rowOf(rect)) ?? []), [column, MARKS[characters[index]]]]);
        }
        const lines = [];
        for (const rect of pending.getClientRects()) {
          const row = rowOf(rect);
          const from = Math.ceil((rect.left - origin.left) / width - 0.01);
          const to = Math.min(columns, Math.round((rect.right - origin.left) / width));
          if (to <= from) continue;
          if (!grid.has(row)) grid.set(row, []);
          const cells = grid.get(row);
          const glyphs = [];
          for (let column = from; column < to; column++) {
            if (cells[column] === undefined || Math.random() < SCRAMBLE_CHANCE) cells[column] = scramble();
            glyphs.push(cells[column]);
          }
          for (const [column, mark] of placed.get(row) ?? []) {
            glyphs[Math.min(Math.max(column, from), to - 1) - from] = mark;
          }
          const line = make("span", "cipher-line", glyphs.join(""));
          line.style.left = `${from * width}px`;
          line.style.top = `${rect.top + rect.height / 2 - origin.top - leading / 2}px`;
          lines.push(line);
        }
        cipher.replaceChildren(...lines);
      };

      return { draw, remove: () => { pending.remove(); cipher.remove(); } };
    };

    // Writes an incoming message out a character every CHAR_MS. Normally it types behind a
    // cursor. For a visitor with transcribe: true, the whole message first shows as scrambled
    // Japanese, holds, then turns into English from the left while the rest keeps scrambling.
    // Either way .text holds only English, a growing start of the message, and the cursor or
    // Japanese trailing it are hidden from screen readers.
    const typeOut = (text, onComplete) => {
      if (reducedMotion()) {
        post(buildMessage("remote", labels.sender, text).message);
        onComplete();
        return;
      }
      const characters = Array.from(text);
      const { message, body, output } = buildMessage("remote", labels.sender, "");
      const cipher = visitor.transcribe === true ? transcriber(body, characters) : null;
      const cursor = cipher ? null : make("span", "cursor");
      if (cursor) {
        cursor.setAttribute("aria-hidden", "true");
        body.append(cursor);
      }
      // Screen readers hear the finished message instead of every character.
      log.setAttribute("aria-busy", "true");
      post(message);
      cipher?.draw(0);
      const started = performance.now() + (cipher ? TRANSCRIBE_HOLD_MS : 0);
      const timer = setInterval(() => {
        const count = Math.max(0, Math.min(characters.length, Math.floor((performance.now() - started) / CHAR_MS)));
        output.textContent = characters.slice(0, count).join("");
        cipher?.draw(count);
        scrollLog();
        if (count === characters.length) {
          clearInterval(timer);
          cursor?.remove();
          cipher?.remove();
          log.setAttribute("aria-busy", "false");
          onComplete();
        }
      }, CHAR_MS);
    };

    // Each message, and the stage change after the last one, waits PAUSE_MS.
    const play = (texts, onDone) => {
      const step = (index) => {
        setTimeout(() => {
          if (index === texts.length) onDone();
          else typeOut(texts[index], () => step(index + 1));
        }, PAUSE_MS);
      };
      step(0);
    };

    const openChannel = () => {
      $("#chat-user").textContent = visitor.name;
      setStage("intro");
      post(make("p", "system", `CHANNEL OPEN ${clock()}`));
      play(visitor.intro, () => {
        accept.disabled = false;
        decline.disabled = false;
        choices.hidden = false;
        setStage("choice");
        scrollLog();
      });
    };

    // Loads the visitor's icon during the animation. The slot shows only once the image has
    // loaded, so a visitor without an icon, or with a path that does not resolve, gets the
    // full-width log instead of an empty frame.
    const loadIcon = () => {
      const slot = $("#chat-icon-slot");
      const icon = $("#chat-icon");
      slot.hidden = true;
      if (visitor.icon === undefined) return;
      icon.addEventListener("load", () => {
        slot.hidden = false;
      }, { once: true });
      icon.addEventListener("error", () => {
        console.warn(`The icon for ${visitor.id} did not load: ${visitor.icon}`);
      }, { once: true });
      icon.src = visitor.icon;
    };

    const playAnimation = () => {
      const output = $("#animation-output");
      output.replaceChildren();
      $("#animation-user").textContent = visitor.name;
      setStage("animation");
      let stop = null;
      const finish = (event) => {
        // Holding the Enter that confirmed the name auto-repeats it; only a fresh press skips.
        if (event?.repeat) return;
        if (stageOf() !== "animation") return;
        for (const type of SKIP_EVENTS) document.removeEventListener(type, finish);
        if (typeof stop === "function") stop();
        openChannel();
      };
      for (const type of SKIP_EVENTS) document.addEventListener(type, finish);
      const animation = ANIMATIONS[visitor.animation ?? "uplink"];
      stop = animation({ output, name: visitor.name, reduced: reducedMotion(), done: finish });
    };

    const choose = (branch, label) => {
      if (stageOf() !== "choice") return;
      accept.disabled = true;
      decline.disabled = true;
      choices.hidden = true;
      setStage("response");
      post(buildMessage("user", visitor.name, label).message);
      play(visitor[branch], () => {
        setStage("done");
        post(make("p", "system", "END OF TRANSMISSION"));
      });
    };

    for (const user of content.users) select.append(new Option(user.name, user.id));
    select.value = "";
    const syncConfirm = () => {
      confirmButton.disabled = select.value === "";
    };
    select.addEventListener("change", syncConfirm);
    select.addEventListener("input", syncConfirm);
    // macOS opens the option menu on arrow keys instead of stepping the value, so step it
    // here to make arrow-key selection behave the same on every platform.
    select.addEventListener("keydown", (event) => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (!step || event.altKey || event.metaKey) return;
      event.preventDefault();
      select.selectedIndex = Math.min(select.options.length - 1, Math.max(0, select.selectedIndex + step));
      syncConfirm();
    });
    syncConfirm();

    confirmButton.addEventListener("click", (event) => {
      // Without this, the confirming click, or a repeat from a held Enter, would bubble into
      // the skip listeners added next.
      event.stopPropagation();
      const user = content.users.find((candidate) => candidate.id === select.value);
      if (!user || stageOf() !== "select") return;
      visitor = user;
      loadIcon();
      playAnimation();
    });
    accept.addEventListener("click", () => choose("accept", labels.acceptLabel));
    decline.addEventListener("click", () => choose("decline", labels.declineLabel));

    boot(content.bootLines ?? [], () => setStage("select"));
  };

  // Check content.js, then run the page or show what to fix. The HUD date is the one written in
  // index.html; nothing here changes it.
  let content;
  let problem;
  try {
    content = window.CHAT_CONTENT;
    problem = validate(content);
  } catch {
    problem = "CHAT_CONTENT could not be read.";
  }
  if (problem) {
    $("#error-detail").textContent = problem;
    setStage("error");
  } else {
    run(content);
  }
})();

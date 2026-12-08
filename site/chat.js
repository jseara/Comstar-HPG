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

  // Splits a boot line either side of the logo's tail: at a "|" if the owner placed one,
  // otherwise at the space nearest the middle. A line without spaces sits left of the tail.
  const splitLine = (line) => {
    const bar = line.indexOf("|");
    if (bar !== -1) return [line.slice(0, bar).trim(), line.slice(bar + 1).trim()];
    const middle = line.length / 2;
    let split = -1;
    for (let index = line.indexOf(" "); index !== -1; index = line.indexOf(" ", index + 1)) {
      if (split === -1 || Math.abs(index - middle) < Math.abs(split - middle)) split = index;
    }
    return split === -1 ? [line, ""] : [line.slice(0, split).trim(), line.slice(split + 1).trim()];
  };

  // The ComStar logo opens out of a beam, holds with a boot line picked at random, then
  // collapses like a tube switching off, and onDone shows the select screen. Any key, click or
  // tap skips it. It waits for the logo to load so the flicker is not spent on an empty
  // screen, but never for long. body[data-boot] names the phase the CSS animates.
  const boot = (lines, onDone) => {
    const line = lines.length > 0 ? lines[Math.floor(Math.random() * lines.length)] : "";
    const [left, right] = splitLine(line);
    $("#boot-line-left").textContent = left;
    $("#boot-line-right").textContent = right;
    $("#boot-line").hidden = line === "";
    const readable = line.replace("|", "").length;
    const hold = line === "" ? BOOT_HOLD_MS
      : Math.min(BOOT_HOLD_LIMIT_MS, Math.max(BOOT_HOLD_MS, 1000 + readable * BOOT_HOLD_PER_CHAR_MS));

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

    const typeOut = (text, onComplete) => {
      if (reducedMotion()) {
        post(buildMessage("remote", labels.sender, text).message);
        onComplete();
        return;
      }
      const { message, body, output } = buildMessage("remote", labels.sender, "");
      const cursor = make("span", "cursor");
      cursor.setAttribute("aria-hidden", "true");
      body.append(cursor);
      // Screen readers hear the finished message instead of every character.
      log.setAttribute("aria-busy", "true");
      post(message);
      const characters = Array.from(text);
      const started = performance.now();
      const timer = setInterval(() => {
        const count = Math.min(characters.length, Math.floor((performance.now() - started) / CHAR_MS));
        output.textContent = characters.slice(0, count).join("");
        scrollLog();
        if (count === characters.length) {
          clearInterval(timer);
          cursor.remove();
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
      playAnimation();
    });
    accept.addEventListener("click", () => choose("accept", labels.acceptLabel));
    decline.addEventListener("click", () => choose("decline", labels.declineLabel));

    boot(content.bootLines ?? [], () => setStage("select"));
  };

  const start = () => {
    const now = new Date();
    // An in-universe date: the same day, one thousand years on.
    $("#hpg-date").textContent = `${now.getFullYear() + 1000}.${pad(now.getMonth() + 1)}.${pad(now.getDate())}`;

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
      return;
    }
    run(content);
  };

  start();
})();

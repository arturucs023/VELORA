#!/usr/bin/env node
/*
 * Guarda la cookie de sesión de DescargasDD.
 *
 * Abre Edge (o Chrome) en modo visible en https://descargasdd.org/. Inicia
 * sesión con tu cuenta en la ventana; cuando el foro muestre tu usuario, el
 * script guarda las cookies en %APPDATA%/debrid-pelis/descargasdd.json y el
 * proveedor Python las reutiliza. No se guardan usuario ni contraseña.
 *
 * Uso: node scripts/refresh_descargasdd_cookie.js
 */
"use strict";

const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const TARGET = "https://descargasdd.org/";
const PROFILE = path.join(os.tmpdir(), "velora-descargasdd");
const TIMEOUT_MS = 180_000;
const POLL_MS = 2_000;

function findBrowser() {
  const candidates = [
    process.env.EDGE_PATH,
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  ].filter(Boolean);
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) return candidate;
  }
  return "";
}

function configPath() {
  const base = process.env.APPDATA
    ? path.join(process.env.APPDATA, "debrid-pelis")
    : path.join(os.homedir(), ".config", "debrid-pelis");
  return path.join(base, "descargasdd.json");
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function closeBrowser(proc) {
  if (!proc || proc.killed) return;
  if (process.platform === "win32") {
    try {
      spawnSync("taskkill", ["/PID", String(proc.pid), "/T", "/F"], {
        stdio: "ignore",
      });
    } catch {
      /* ignore */
    }
  }
  try {
    proc.kill("SIGKILL");
  } catch {
    /* ignore */
  }
}

async function main() {
  const browser = findBrowser();
  if (!browser) {
    throw new Error(
      "No se encontró Edge ni Chrome. Define EDGE_PATH con la ruta del navegador."
    );
  }
  fs.mkdirSync(PROFILE, { recursive: true });
  const port = 10720 + Math.floor(Math.random() * 80);
  console.log("Abriendo", browser);
  console.log("Inicia sesión en la ventana. Esperando hasta 3 minutos…");
  const proc = spawn(
    browser,
    [
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      "--remote-debugging-port=" + port,
      "--user-data-dir=" + PROFILE,
      "--window-size=1100,820",
      "--window-position=60,60",
      "about:blank",
    ],
    { stdio: "ignore" }
  );

  let ws = null;
  try {
    let ready = false;
    for (let index = 0; index < 120; index += 1) {
      try {
        const response = await fetch(`http://127.0.0.1:${port}/json/version`);
        if (response.ok) {
          ready = true;
          break;
        }
      } catch {
        /* still starting */
      }
      await sleep(200);
    }
    if (!ready) throw new Error("El navegador no abrió el puerto de depuración");

    const pages = await (
      await fetch(`http://127.0.0.1:${port}/json/list`)
    ).json();
    const page = pages.find((item) => item.type === "page");
    if (!page) throw new Error("No hay pestaña disponible en el navegador");

    ws = new WebSocket(page.webSocketDebuggerUrl);
    let messageId = 0;
    const pending = new Map();
    const send = (method, params = {}) =>
      new Promise((resolve, reject) => {
        const id = ++messageId;
        const timer = setTimeout(() => {
          pending.delete(id);
          reject(new Error("Tiempo de espera en " + method));
        }, 20_000);
        pending.set(id, {
          resolve: (value) => {
            clearTimeout(timer);
            resolve(value);
          },
          reject: (error) => {
            clearTimeout(timer);
            reject(error);
          },
        });
        ws.send(JSON.stringify({ id, method, params }));
      });

    ws.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (!message.id || !pending.has(message.id)) return;
      const entry = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) entry.reject(new Error(message.error.message));
      else entry.resolve(message.result);
    });

    await new Promise((resolve, reject) => {
      ws.addEventListener("open", resolve, { once: true });
      ws.addEventListener("error", reject, { once: true });
      setTimeout(
        () => reject(new Error("No se pudo conectar con el navegador")),
        10_000
      );
    });
    await send("Page.enable");
    await send("Runtime.enable");
    await send("Network.enable");
    await send("Page.navigate", { url: TARGET });

    const deadline = Date.now() + TIMEOUT_MS;
    let cookieHeader = "";
    let userAgent = "";
    const host = new URL(TARGET).hostname.replace(/^www\./i, "");
    while (Date.now() < deadline) {
      await sleep(POLL_MS);
      let title = "";
      let text = "";
      try {
        const state = await send("Runtime.evaluate", {
          expression:
            "JSON.stringify({title:document.title,ua:navigator.userAgent,text:document.body?document.body.innerText.slice(0,1200):''})",
          returnByValue: true,
        });
        const info = JSON.parse(state.result.value);
        title = info.title || "";
        text = info.text || "";
        userAgent = info.ua || userAgent;
      } catch {
        continue;
      }

      const response = await send("Network.getAllCookies");
      const cookies = response.cookies.filter(
        (item) =>
          item.domain === host ||
          item.domain === "." + host ||
          item.domain.endsWith("." + host)
      );
      const authCookie = cookies.find(
        (item) =>
          /^(bb_|vb_)/i.test(item.name) &&
          /(userid|sessionhash|password|lastvisit|lastactivity)/i.test(
            item.name
          )
      );
      const loggedIn =
        /cerrar sesión|salir|panel de control|tu cuenta|mi cuenta/i.test(
          text
        ) && !/iniciar sesión|registrarse/i.test(text);
      if (authCookie || loggedIn && cookies.length > 0) {
        cookieHeader = cookies
          .filter((item) => item.value)
          .map((item) => `${item.name}=${item.value}`)
          .join("; ");
        break;
      }
      console.log(
        "Esperando inicio de sesión…",
        title || "(sin título)",
        cookies.length ? "" : "(sin cookies)"
      );
    }

    if (!cookieHeader) {
      throw new Error(
        "No se detectó la sesión. Inicia sesión en la ventana y vuelve a ejecutar el script."
      );
    }

    const target = configPath();
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(
      target,
      JSON.stringify(
        {
          cookie: cookieHeader,
          user_agent: userAgent,
          obtained_at: new Date().toISOString(),
        },
        null,
        2
      ) + "\n",
      "utf8"
    );
    console.log("Cookie guardada en", target);
    console.log("Cookies incluidas:", cookieHeader.split(";").length);
  } finally {
    try {
      if (ws) ws.close();
    } catch {
      /* ignore */
    }
    closeBrowser(proc);
  }
}

main().catch((error) => {
  console.error("ERROR:", error.message);
  process.exitCode = 1;
});

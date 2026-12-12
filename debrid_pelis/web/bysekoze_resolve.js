/* Resolvedor de Bysekoze (antiguo Filemoon) para Seriesgod.
 *
 * Uso: node bysekoze_resolve.js https://bysekoze.com/e/<code>
 * Salida: {"ok":true,"sources":[...],"tracks":[...],"expires_at":"..."}
 *
 * El reproductor exige un proof-of-work propio (hash de 512 palabras) y
 * devuelve el playback cifrado con AES-256-GCM. Todo se resuelve aquí para
 * que Python no necesite Node ni criptografía más allá de invocar este script.
 */

const crypto = require("crypto");

const USER_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " +
  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36";

const BE = 512;
const LT = BE - 1;
const DR = 2;
const LR = 2654435761;
const HR = 2246822519;

function rotl(x, n) {
  return ((x << n) | (x >>> (32 - n))) >>> 0;
}

function imul(a, b) {
  return Math.imul(a, b) >>> 0;
}

function ye(t) {
  t[0] = (t[0] + t[1]) >>> 0;
  t[3] = rotl(t[3] ^ t[0], 16);
  t[2] = (t[2] + t[3]) >>> 0;
  t[1] = rotl(t[1] ^ t[2], 12);
  t[0] = (t[0] + t[1]) >>> 0;
  t[3] = rotl(t[3] ^ t[0], 8);
  t[2] = (t[2] + t[3]) >>> 0;
  t[1] = rotl(t[1] ^ t[2], 7);
}

function gr(bytes) {
  const e = new Uint32Array([
    1779033703, 3144134277, 1013904242, 2773480762,
  ]);
  for (let i = 0; i < bytes.length; i += 1) {
    e[0] = (e[0] + bytes[i]) >>> 0;
    e[0] = rotl(e[0], 7);
    ye(e);
  }
  for (let i = 0; i < 8; i += 1) ye(e);
  const r = new Uint32Array(BE);
  for (let i = 0; i < BE; i += 1) {
    ye(e);
    r[i] = (e[0] ^ e[2]) >>> 0;
  }
  for (let i = 0; i < DR; i += 1) {
    for (let s = 0; s < BE; s += 1) {
      const a = r[s] & LT;
      let c = (r[s] + r[a]) >>> 0;
      c = rotl(c, 13);
      c = (c ^ imul(r[(s + 1) & LT], LR)) >>> 0;
      r[s] = c;
      e[0] = (e[0] ^ c) >>> 0;
      ye(e);
    }
  }
  const out = new Uint32Array(8);
  const o = BE / 8;
  for (let i = 0; i < 8; i += 1) {
    ye(e);
    let s = e[0];
    const a = i * o;
    for (let c = 0; c < o; c += 1) {
      const d = r[a + c];
      s = (s + d) >>> 0;
      s = rotl(s, 5);
      s = (s ^ imul(d, HR)) >>> 0;
    }
    out[i] = (s ^ e[2]) >>> 0;
  }
  return out;
}

function leadingZeroBits(words) {
  let bits = 0;
  for (const word of words) {
    if (word === 0) {
      bits += 32;
      continue;
    }
    return bits + Math.clz32(word);
  }
  return bits;
}

function solvePow(nonce, difficulty, max = 5000000) {
  const prefix = Buffer.from(`${nonce}:`, "utf8");
  for (let i = 0; i < max; i += 1) {
    const data = Buffer.concat([prefix, Buffer.from(String(i), "utf8")]);
    if (leadingZeroBits(gr(data)) >= difficulty) return String(i);
  }
  return "";
}

function b64url(value) {
  const normalized = String(value || "")
    .replace(/-/g, "+")
    .replace(/_/g, "/");
  return Buffer.from(normalized, "base64");
}

function decryptPlayback(playback) {
  if (!playback || !Array.isArray(playback.key_parts)) {
    throw new Error("Playback sin key_parts");
  }
  let parts = playback.key_parts.slice();
  const version = String(playback.version || "").trim();
  const permutations = {};
  for (let n = 1; n <= 20; n += 1) permutations[String(n)] = [n, 31 - n];
  if (permutations[version]) {
    const selected = permutations[version]
      .filter((index) => index >= 1 && index <= parts.length)
      .map((index) => parts[index - 1])
      .filter((part) => typeof part === "string" && part.length > 0);
    if (selected.length > 0) parts = selected;
  }
  const key = Buffer.concat(parts.map(b64url));
  if (key.length !== 32) throw new Error(`Clave AES inesperada: ${key.length}`);
  const iv = b64url(playback.iv);
  const payload = b64url(playback.payload);
  const tag = payload.subarray(payload.length - 16);
  const ciphertext = payload.subarray(0, payload.length - 16);
  const decipher = crypto.createDecipheriv("aes-256-gcm", key, iv);
  decipher.setAuthTag(tag);
  const plaintext = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
  return JSON.parse(plaintext.toString("utf8"));
}

async function jsonRequest(url, options) {
  const response = await fetch(url, options);
  const text = await response.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch (_error) {
    throw new Error(`Respuesta no JSON (${response.status}): ${text.slice(0, 160)}`);
  }
  if (!response.ok) {
    throw new Error(data.error || `HTTP ${response.status}`);
  }
  return data;
}

async function resolve(embedUrl) {
  const parsed = new URL(embedUrl);
  const code = parsed.pathname.split("/").filter(Boolean).pop();
  if (!code) throw new Error("Enlace de Bysekoze no válido");

  const base = parsed.origin;
  const headers = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    Referer: embedUrl,
    Origin: base,
  };

  const page = await fetch(embedUrl, {
    headers: { ...headers, Accept: "text/html,application/xhtml+xml" },
    redirect: "follow",
  });
  if (!page.ok) throw new Error(`Embed HTTP ${page.status}`);
  await page.text();

  const captcha = await jsonRequest(`${base}/api/videos/${code}/captcha`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json", Accept: "application/json" },
    body: "{}",
  });
  const solution = solvePow(captcha.pow_nonce, Number(captcha.pow_difficulty || 16));
  if (!solution) throw new Error("No se pudo resolver el proof-of-work");

  const verify = await jsonRequest(`${base}/api/videos/${code}/captcha/verify`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ pow_token: captcha.pow_token, solution }),
  });
  if (verify.status !== "ok" || !verify.token) {
    throw new Error(`Captcha no verificado: ${verify.reason || verify.status}`);
  }

  const payload = await jsonRequest(`${base}/api/videos/${code}/playback`, {
    method: "POST",
    headers: {
      ...headers,
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-Captcha-Token": verify.token,
    },
    body: JSON.stringify({ fingerprint: {} }),
  });
  if (!payload.playback) throw new Error("Playback sin datos");

  const plain = decryptPlayback(payload.playback);
  return {
    sources: Array.isArray(plain.sources) ? plain.sources : [],
    tracks: Array.isArray(plain.tracks) ? plain.tracks : [],
    expires_at: plain.expires_at || payload.playback.expires_at || "",
  };
}

async function main() {
  const embedUrl = String(process.argv[2] || "").trim();
  if (!embedUrl) {
    process.stdout.write(JSON.stringify({ ok: false, error: "Falta la URL" }));
    return;
  }
  try {
    const data = await resolve(embedUrl);
    process.stdout.write(JSON.stringify({ ok: true, ...data }));
  } catch (error) {
    process.stdout.write(
      JSON.stringify({ ok: false, error: error instanceof Error ? error.message : String(error) })
    );
  }
}

main();

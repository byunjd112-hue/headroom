// 서버와 같은 웹 화면(aura/static)을 앱 안에 복사한다 → 화면은 앱에 내장, 데이터는 서버에서.
import { cpSync, mkdirSync, rmSync, copyFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const src = join(here, "..", "..", "..", "aura", "static");
const www = join(here, "..", "www");
rmSync(www, { recursive: true, force: true });
mkdirSync(join(www, "static"), { recursive: true });
cpSync(src, join(www, "static"), { recursive: true });
copyFileSync(join(src, "index.html"), join(www, "index.html"));
console.log("web assets copied →", www);

import fs from "node:fs";
import path from "node:path";

const SRC_DIR = path.resolve(process.cwd(), "src");
const ALLOW_HEX_FILES = new Set([
  path.normalize("src/app/globals.css"),
  path.normalize("src/lib/useThemeColors.ts"),
]);

const FORBIDDEN_PATTERNS = [
  { name: "hardcoded slate/gray/white/black class", regex: /\b(?:text|bg|border|ring|from|via|to)-(?:white|black|slate-\d+(?:\/\d+)?|gray-\d+(?:\/\d+)?)\b/g },
  { name: "arbitrary hex class", regex: /\b(?:text|bg|border)-\[#[0-9a-fA-F]+\]/g },
  { name: "hex color literal", regex: /#[0-9a-fA-F]{3,8}\b/g },
];

function walk(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(full));
    else if (/\.(ts|tsx|css)$/.test(entry.name)) out.push(full);
  }
  return out;
}

let violations = 0;
for (const file of walk(SRC_DIR)) {
  const rel = path.normalize(path.relative(process.cwd(), file));
  const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);

  lines.forEach((line, idx) => {
    for (const pat of FORBIDDEN_PATTERNS) {
      if (pat.name === "hex color literal" && ALLOW_HEX_FILES.has(rel)) continue;
      const matches = line.match(pat.regex);
      if (matches) {
        violations += matches.length;
        console.error(`${rel}:${idx + 1} [${pat.name}] -> ${matches.join(", ")}`);
      }
    }
  });
}

if (violations > 0) {
  console.error(`\nFound ${violations} hardcoded theme violation(s). Use semantic tokens from THEME.md.`);
  process.exit(1);
}
console.log("Theme token check passed: 0 hardcoded color violations.");

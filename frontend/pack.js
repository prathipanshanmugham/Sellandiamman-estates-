// Packs the built scripts and styles once (brotli), so the web server does not have to do it at every visit.
//   node pack.js build/static
const fs = require("fs");
const path = require("path");
const { brotliCompressSync } = require("zlib");

for (const dir of ["js", "css"].map((d) => path.join(process.argv[2], d))) {
  for (const name of fs.readdirSync(dir).filter((f) => /\.(js|css)$/.test(f))) {
    const file = path.join(dir, name);
    fs.writeFileSync(`${file}.br`, brotliCompressSync(fs.readFileSync(file)));
  }
}

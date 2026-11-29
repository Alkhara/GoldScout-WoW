// Test helper for server/src/players.js (tests/test_players.py): reads a JSON list of export texts on stdin and
// prints what parseExport() makes of each, as JSON.
import { pathToFileURL } from "node:url";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const players = await import(pathToFileURL(resolve(here, "..", "server", "src", "players.js")).href);

let input = "";
for await (const chunk of process.stdin) {
  input += chunk;
}
process.stdout.write(JSON.stringify(JSON.parse(input).map((text) => players.parseExport(text))));

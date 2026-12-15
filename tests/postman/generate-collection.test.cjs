const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { Script } = require("node:vm");

test("each request has one self-contained post-response script", () => {
  const collection = JSON.parse(fs.readFileSync(
    path.join(__dirname, "hotelgenie-core.postman_collection.json"), "utf8"));
  assert.equal(collection.event, undefined);
  const requests = collection.item.flatMap(folder => folder.item);
  assert.equal(requests.length, 52);
  for (const request of requests) {
    const postResponse = request.event.filter(event => event.listen === "test");
    assert.equal(postResponse.length, 1, request.name);
    const source = postResponse[0].script.exec.join("\n");
    assert.match(source, /pm\.response\.to\.have\.jsonSchema/);
    assert.doesNotThrow(() => new Script(source, { filename: request.name }));
  }
});

test("the generator reproduces the committed collection", async (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "hotelgenie-postman-"));
  t.after(() => fs.rmSync(directory, { recursive: true }));

  const postman = path.join(directory, "tests/postman");
  const contracts = path.join(directory, "docs/contracts");
  fs.mkdirSync(postman, { recursive: true });
  fs.mkdirSync(contracts, { recursive: true });

  const generator = "generate-collection.cjs";
  const collection = "hotelgenie-core.postman_collection.json";
  const contract = "openapi-public.yaml";
  const source = fs.readFileSync(path.join(__dirname, generator), "utf8");
  const expected = fs.readFileSync(path.join(__dirname, collection), "utf8").replace(/\r\n/g, "\n");
  const openapi = fs.readFileSync(path.join(__dirname, "../../docs/contracts", contract), "utf8");
  const env = { ...process.env, NODE_PATH: require.resolve.paths("yaml").join(path.delimiter) };

  for (const [label, newline] of [["LF", "\n"], ["CRLF", "\r\n"]]) {
    await t.test(label, () => {
      fs.writeFileSync(path.join(postman, generator), source.replace(/\r?\n/g, newline));
      fs.writeFileSync(path.join(postman, collection), expected.replace(/\n/g, newline));
      fs.writeFileSync(path.join(contracts, contract), openapi.replace(/\r?\n/g, newline));

      const run = (...args) => execFileSync(process.execPath, [path.join(postman, generator), ...args], { env });
      assert.match(run("--check").toString(), /52 requests across 7 folders/);
      run();
      assert.equal(fs.readFileSync(path.join(postman, collection), "utf8"), expected);
    });
  }
});

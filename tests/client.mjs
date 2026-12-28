// The SDK uses its documented fetch option for an inherited local connection.
// With a loopback URL it uses the normal built-in fetch implementation.
import { strict as assert } from "node:assert";
import { readFile } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import { Readable } from "node:stream";
import { createRequire } from "node:module";

const { Ollama } = createRequire(import.meta.url)("../build/ollama-js/index.js");
const examples = JSON.parse(await readFile(new URL("../examples/cues.json", import.meta.url)));
const [host, ...fds] = process.argv.slice(2);
const agents = [];

function connected(fd) {
  const agent = new http.Agent({ keepAlive: true, maxSockets: 1 });
  agents.push(agent);
  let opened = false;
  agent.createConnection = () => {
    assert.equal(opened, false, "SDK unexpectedly reconnected");
    opened = true;
    return new net.Socket({ fd, readable: true, writable: true });
  };
  return (url, opts = {}) => new Promise((resolve, reject) => {
    assert.equal(new URL(url).origin, "http://127.0.0.1:11435");
    const req = http.request(url, {
      method: opts.method ?? "GET",
      headers: Object.fromEntries(new Headers(opts.headers)),
      signal: opts.signal,
      agent
    }, res => {
      const headers = new Headers();
      for (let i = 0; i < res.rawHeaders.length; i += 2)
        headers.append(res.rawHeaders[i], res.rawHeaders[i + 1]);
      resolve(new Response(Readable.toWeb(res), { status: res.statusCode, headers }));
    });
    req.on("error", reject);
    req.end(opts.body);
  });
}

const clients = fds.length
  ? fds.map(n => new Ollama({ host, fetch: connected(Number(n)) }))
  : Array.from({length:4}, () => new Ollama({ host }));
const model = "convoy";
const options = {temperature: 0, num_predict: 12};

async function one(client, i) {
  const [cue, expected] = examples[i];
  const chat = Boolean(i % 2);
  const stream = chat
    ? await client.chat({model, messages:[{role:"user",content:cue+":"}], options, stream:true})
    : await client.generate({model, prompt:cue+":", raw:true, options, stream:true});
  let text = "";
  let done = false;
  let chunks = 0;
  for await (const part of stream) {
    assert.equal(done, false);
    assert.equal(part.model, model);
    assert.ok(part.created_at);
    if (chat) assert.equal(part.message.role, "assistant");
    text += chat ? part.message.content : part.response;
    if (part.done) {
      assert.equal(part.done_reason,"stop");
      assert.equal(part.eval_count,Buffer.byteLength(expected));
      done = true;
    }
    chunks++;
  }
  assert.ok(done && chunks > 1);
  assert.equal(text, expected);
  return text;
}

try {
  const first = clients[0];
  assert.equal((await first.list()).models[0].model, model);
  const [loaded] = (await first.ps()).models;
  assert.equal(loaded.model, model);
  assert.equal(loaded.size_vram, 0);
  assert.ok(loaded.context_length > 0);
  const answers = await Promise.all(clients.map(one));
  const short = await first.generate({model, prompt:"France:",raw:true,
                                      options:{...options,stop:["ris"]}});
  assert.equal(short.response,"Pa");
  assert.equal((await first.chat({model, messages:[{role:"user",content:"river:"}],
                                 options:{...options,num_predict:2}})).message.content,"fl");
  await assert.rejects(first.generate({model:"absent",prompt:"test"}),
                       err => err.status_code === 404);
  console.log(JSON.stringify({client:"ollama-js",version:"0.6.3",node:process.version,
    transport:fds.length ? "inherited" : "tcp",streams:answers.length,answers,
    api:["chat","generate","list","ps"],error_codes:[404]}));
} finally {
  for (const agent of agents) agent.destroy();
}

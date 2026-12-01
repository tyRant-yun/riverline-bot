// Use the product parent boundary; do not reproduce its timeout/fallback logic.
import { createInterface } from 'node:readline';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

process.env.PYTHONDONTWRITEBYTECODE = '1';
const product = resolve(process.argv[2]);
const { BotRegistry, botCatalog } = await import(
  pathToFileURL(resolve(product, 'runtime/bots/registry.ts')).href
);
const provider = 'hu-v2.2.2-experimental';
const registry = new BotRegistry();
try {
  if (!botCatalog().find((entry) => entry.id === provider)?.available)
    throw Error('Pinned HU package unavailable; this harness never installs it');
  await registry.warm(provider);
  console.log(JSON.stringify({ ready: true, provider,
    entry: 'runtime/bots/registry.ts:BotRegistry -> HuWorker -> engines/bot/worker.py -> V2Runtime' }));
  for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
    let frame;
    try {
      if (Buffer.byteLength(line) > 65536) throw Error('Bridge input exceeds 64KiB');
      frame = JSON.parse(line);
      if (Object.keys(frame).sort().join(',') !== 'id,request')
        throw Error('Strict bridge envelope required');
      const result = await registry.decide(provider, frame.request);
      console.log(JSON.stringify({ id: frame.id, ok: true, result }));
    } catch (error) {
      console.log(JSON.stringify({ id: frame?.id ?? null, ok: false, error: String(error) }));
    }
  }
} finally {
  registry.close();
}

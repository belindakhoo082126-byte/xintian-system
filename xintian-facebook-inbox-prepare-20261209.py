#!/usr/bin/env python3
"""Prepare-only Facebook inbox patch. Does not deploy, edit env, or restart."""
from pathlib import Path
import hashlib, json, os, subprocess, tempfile

SOURCE = "import express, { type Express } from 'express';\nimport { createHash, createHmac, timingSafeEqual, randomUUID } from 'node:crypto';\nimport { promises as fs } from 'node:fs';\nimport path from 'node:path';\n\nasync function savePacket(raw: Buffer, directory: string) {\n  await fs.mkdir(directory, { recursive: true, mode: 0o700 });\n  const name = createHash('sha256').update(raw).digest('hex') + '.json';\n  const target = path.join(directory, name);\n  const temporary = path.join(directory, '.' + randomUUID() + '.tmp');\n  try {\n    const file = await fs.open(temporary, 'wx', 0o600);\n    try { await file.writeFile(raw); await file.sync(); } finally { await file.close(); }\n    try { await fs.link(temporary, target); }\n    catch (error: any) {\n      if (error.code !== 'EEXIST') throw error;\n      const existing = await fs.readFile(target);\n      if (!existing.equals(raw)) throw new Error('Inbox integrity failure');\n    }\n    const dir = await fs.open(directory, 'r');\n    try { await dir.sync(); } finally { await dir.close(); }\n  } finally { await fs.unlink(temporary).catch(() => {}); }\n}\n\nexport function registerFacebookVerification(app: Express) {\n  app.get('/api/facebook/webhook', (req, res) => {\n    res.setHeader('Cache-Control', 'no-store');\n    const expected = process.env.FB_VERIFY_TOKEN;\n    const received = req.query['hub.verify_token'];\n    const challenge = req.query['hub.challenge'];\n    if (!expected) { res.sendStatus(503); return; }\n    if (req.query['hub.mode'] !== 'subscribe' || typeof received !== 'string' ||\n        typeof challenge !== 'string' || !challenge.length || challenge.length > 1024) {\n      res.sendStatus(403); return;\n    }\n    const a = Buffer.from(expected), b = Buffer.from(received);\n    if (a.length !== b.length || !timingSafeEqual(a, b)) { res.sendStatus(403); return; }\n    res.status(200).type('text/plain').send(challenge);\n  });\n\n  app.post('/api/facebook/webhook', (req, res, next) => {\n    res.setHeader('Cache-Control', 'no-store');\n    if (process.env.FB_WEBHOOK_RECEIVE_ENABLED !== '1') {\n      res.setHeader('Retry-After', '60'); res.sendStatus(503); return;\n    }\n    next();\n  }, express.raw({ type: 'application/json', limit: '1mb', inflate: false }), (req, res) => {\n    void (async () => {\n      const secret = process.env.FB_APP_SECRET;\n      const page = process.env.FB_PAGE_ID;\n      const storage = process.env.STATE_DIRECTORY || process.env.ERP_STORAGE_DIR;\n      if (!secret || !page || !/^\\d+$/.test(page) || !storage || !path.isAbsolute(storage) || storage.includes(':')) {\n        res.sendStatus(503); return;\n      }\n      const signature = req.get('X-Hub-Signature-256');\n      const raw = req.body;\n      if (!Buffer.isBuffer(raw) || !signature || !/^sha256=[a-f0-9]{64}$/.test(signature)) {\n        res.sendStatus(403); return;\n      }\n      const expected = createHmac('sha256', secret).update(raw).digest();\n      if (!timingSafeEqual(expected, Buffer.from(signature.slice(7), 'hex'))) {\n        res.sendStatus(403); return;\n      }\n      let body: any;\n      try { body = JSON.parse(raw.toString('utf8')); }\n      catch { res.sendStatus(400); return; }\n      if (!body || body.object !== 'page' || !Array.isArray(body.entry) || !body.entry.length ||\n          body.entry.some((e: any) => !e || typeof e.id !== 'string' ||\n            (e.changes !== undefined && !Array.isArray(e.changes)) ||\n            (e.messaging !== undefined && !Array.isArray(e.messaging)))) {\n        res.sendStatus(400); return;\n      }\n      // Other Pages are acknowledged without storing or processing their data.\n      const entries = body.entry.filter((e: any) => e.id === page);\n      if (!entries.length) { res.status(200).send('EVENT_RECEIVED'); return; }\n      // Preserve original bytes for a single-Page packet; strip unrelated Pages from mixed packets.\n      const accepted = entries.length === body.entry.length ? raw :\n        Buffer.from(JSON.stringify({ object: 'page', entry: entries }));\n      await savePacket(accepted, path.join(storage, 'facebook-inbox'));\n      res.status(200).send('EVENT_RECEIVED');\n    })().catch(() => {\n      console.error('[Facebook] Inbox storage failed');\n      if (!res.headersSent) res.sendStatus(503);\n    });\n  });\n}\n"
TESTS = "const { createRequire } = require('node:module');\nconst req = createRequire(process.env.ERP_PROJECT + '/package.json');\nconst express = req('express');\nconst { registerFacebookVerification } = require('./receiver.cjs');\nconst assert = require('node:assert/strict');\nconst fs = require('node:fs/promises');\nconst os = require('node:os');\nconst path = require('node:path');\nconst {createHmac} = require('node:crypto');\n(async () => {\n  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'xintian-inbox-test-'));\n  Object.assign(process.env, {FB_APP_SECRET:'test-secret',FB_PAGE_ID:'250376501495005',FB_VERIFY_TOKEN:'test-token',STATE_DIRECTORY:dir,FB_WEBHOOK_RECEIVE_ENABLED:'1'});\n  const app = express(); registerFacebookVerification(app);\n  // Match the deployment ordering; the generic parser must come after this route.\n  app.use(express.json());\n  app.use((error, request, response, next) => response.sendStatus(error.status || 500));\n  const server = app.listen(0,'127.0.0.1');\n  await new Promise(resolve => server.listening ? resolve() : server.once('listening',resolve));\n  const url = `http://127.0.0.1:${server.address().port}/api/facebook/webhook`;\n  let count=0;\n  async function send(body, wanted, signature) {\n    const raw = typeof body === 'string' ? body : JSON.stringify(body);\n    const sig = signature === undefined ? 'sha256=' + createHmac('sha256','test-secret').update(raw).digest('hex') : signature;\n    const r = await fetch(url,{method:'POST',headers:{'content-type':'application/json','X-Hub-Signature-256':sig},body:raw});\n    assert.equal(r.status,wanted); await r.text(); count++;\n  }\n  try {\n    let r=await fetch(url+'?hub.mode=subscribe&hub.verify_token=test-token&hub.challenge=123');\n    assert.equal(r.status,200);assert.equal(await r.text(),'123');count++;\n    r=await fetch(url+'?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=123');assert.equal(r.status,403);await r.text();count++;\n    const packet={object:'page',entry:[{id:'250376501495005',changes:[{field:'feed',value:{comment_id:'test-1',message:'AAA+1'}}]}]};\n    delete process.env.FB_WEBHOOK_RECEIVE_ENABLED;await send(packet,503);process.env.FB_WEBHOOK_RECEIVE_ENABLED='1';\n    await send(packet,403,'sha256='+'0'.repeat(64));\n    await send(packet,403,'bad');\n    await send('{',400);\n    await send({object:'page',entry:{}},400);\n    await send({object:'page',entry:[{id:'250376501495005',changes:{}}]},400);\n    await send({object:'page',entry:[{id:'999',changes:[]}]},200);\n    await assert.rejects(fs.access(path.join(dir,'facebook-inbox')));count++;\n    await send(packet,200);\n    const inbox=path.join(dir,'facebook-inbox');\n    let names=await fs.readdir(inbox);assert.equal(names.length,1);assert.deepEqual(JSON.parse(await fs.readFile(path.join(inbox,names[0]),'utf8')),packet);count++;\n    assert.equal((await fs.stat(path.join(inbox,names[0]))).mode & 0o777,0o600);count++;\n    await Promise.all(Array.from({length:8},()=>send(packet,200)));\n    assert.equal((await fs.readdir(inbox)).length,1);count++;\n    await send({object:'page',entry:[...packet.entry,{id:'999',changes:[{value:'private-other-page'}]}]},200);\n    names=await fs.readdir(inbox);for(const name of names)assert.ok(!(await fs.readFile(path.join(inbox,name),'utf8')).includes('private-other-page'));count++;\n    process.env.STATE_DIRECTORY=path.join(dir,'blocked');await fs.writeFile(process.env.STATE_DIRECTORY,'file');await send(packet,503);\n    process.env.STATE_DIRECTORY=dir;\n    await send(' '.repeat(1024*1024+1),413);\n    console.log(`${count} checks passed; no Meta connection, replies, or orders.`);\n  } finally {\n    await new Promise(resolve=>server.close(resolve));await fs.rm(dir,{recursive:true,force:true});\n  }\n})().catch(error=>{console.error(error);process.exitCode=1;});\n"

def digest(data): return hashlib.sha256(data).hexdigest()
def main():
    if os.geteuid() != 0:
        raise SystemExit("请在服务器 root 终端执行。")
    root = Path("/opt/xintian-erp-test")
    node = Path("/opt/xintian-erp-runtime/node22/bin/node")
    entry = root / "server/_core/index.ts"
    receiver = root / "server/facebookVerification.ts"
    esbuild = root / "node_modules/.bin/esbuild"
    if not all(p.is_file() for p in (entry, receiver, node, esbuild)):
        raise SystemExit("必要文件不存在，未修改线上文件。")
    text = entry.read_text()
    original = receiver.read_bytes()
    marker = 'import { registerFacebookVerification } from "../facebookVerification";'
    if text.count(marker) != 1 or text.count("  registerFacebookVerification(app);") != 1:
        raise SystemExit("启动入口与预期不同，未修改线上文件。")
    if text.index("  registerFacebookVerification(app);") > text.index("app.use(express.json("):
        raise SystemExit("接口注册顺序异常，未修改线上文件。")
    stage = Path(tempfile.mkdtemp(prefix="xintian-facebook-inbox-", dir="/root"))
    os.chmod(stage, 0o700)
    source = stage / "facebookVerification.ts"
    source.write_text(SOURCE)
    (stage / "test.cjs").write_text(TESTS)
    environment = dict(os.environ)
    environment["PATH"] = str(node.parent) + ":" + environment.get("PATH", "")
    environment["NODE_PATH"] = str(root / "node_modules")
    environment["ERP_PROJECT"] = str(root)
    subprocess.run([str(esbuild), str(source), "--bundle", "--platform=node", "--format=cjs", "--external:express", "--outfile=" + str(stage / "receiver.cjs")], env=environment, check=True)
    subprocess.run([str(node), str(stage / "test.cjs")], env=environment, check=True)
    patched_entry = text.replace(marker, 'import { registerFacebookVerification } from ' + json.dumps(str(source)) + ';', 1)
    subprocess.run([str(esbuild), "--loader=ts", "--platform=node", "--packages=external", "--bundle", "--format=esm", "--outfile=" + str(stage / "index.mjs")], input=patched_entry, text=True, cwd=entry.parent, env=environment, check=True)
    subprocess.run([str(node), "--check", str(stage / "index.mjs")], check=True)
    manifest = {
        "source_sha256": digest(source.read_bytes()),
        "build_sha256": digest((stage / "index.mjs").read_bytes()),
        "previous_receiver_sha256": digest(original),
        "entry_sha256": digest(entry.read_bytes()),
        "previous_backend_sha256": digest((root / "dist/index.js").read_bytes()),
    }
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("准备完成，目录：" + str(stage))
    print("未替换线上源码或后端，未读取密钥，未重启服务，未连接 Meta。")
    print("此版本仅可靠保存事件；相同请求去重，不包含自动回复或捉单处理。")
if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        raise SystemExit("构建或测试失败，未替换线上文件。")

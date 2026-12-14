#!/usr/bin/env python3
BEFORE={'server/facebookVerification.ts': '294a0d1033cd5191141d16765e7907fa18983112405c822cc47d3e233c5b6147', 'server/routers.ts': '479a4ee834c705da732c3c75104bfc4957f3679a0efadabf099b3a30e85eaedd', 'drizzle/schema.ts': 'fa4eb21d0d3a0ca8039d6b60ab991c8e451bdd642771099068305f23044ab3f8', 'client/src/pages/Chat.tsx': 'ffcbbfe9effd99dc71652fe067867a1afbe58fd2dd7ed9ff71471f6af56c8810'}
AFTER={'server/facebookVerification.ts': '919c8081c8da8fa83f0038008f2af36f2865e21e7609203268f4f01c74b14c49', 'server/routers.ts': '7a48df946a0eda733b6749975c6d37ea1a03f84fae47a34c7892e19059e09aa1', 'drizzle/schema.ts': 'c796eec78d689fdf9d36fab0639bde3a30a161e6fa1662afbc4a54904cdb3091', 'client/src/pages/Chat.tsx': 'b5f6a0adea2fcf85bc91b3b72f5f783892f7ba4b7a38fd87b0dad152a6fd1959', 'server/messengerInbox.ts': 'cc939dbb7c5318df90d245aafdbbed48486fb5d7a08f932435035d90f033713c'}
MIGRATION_HASH='399d2c8925ebb7d5f16741769c2d24672a93ef921d6fd614aa0e58ca8d26ec46'
from pathlib import Path
import hashlib,json,os,shutil,subprocess,sys,tempfile,time,urllib.request
ROOT=Path('/opt/xintian-erp-test'); SERVICE='xintian-erp-test.service'; NODE='/opt/xintian-erp-runtime/node22/bin/node'; DB='xintian_erp_test'
ENV=Path('/etc/xintian-erp/test.env'); PUBLIC=ROOT/'dist/public'; BACKEND=ROOT/'dist/index.js'
OTHER=['xintian.service','xintian-bot.service','xintian-studio.service','xintian-dev.service','mysql.service']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def run(args,**kwargs):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=40,**kwargs).strip()
def sql(statement):return run(['mysql','--protocol=socket','--user=root','--batch','--skip-column-names',DB,'-e',statement])
def service_state(name):return run(['systemctl','show',name,'-p','ActiveState','--value'])
def live_env():
 pid=run(['systemctl','show',SERVICE,'-p','MainPID','--value'])
 if not pid.isdigit() or pid=='0':raise RuntimeError('ERP 未运行')
 return dict(v.split(b'=',1) for v in Path('/proc/'+pid+'/environ').read_bytes().split(b'\0') if b'=' in v)
def relevant(env):return {k:v for k,v in env.items() if k.startswith(b'FB_') or k in [b'BOUNDED_INVENTORY_ENABLED',b'ERP_STORAGE_DIR']}
def check_env(env):
 if env.get(b'FB_PAGE_ID')!=b'250376501495005':raise RuntimeError('Facebook 主页编号不匹配')
 if env.get(b'FB_WEBHOOK_RECEIVE_ENABLED')!=b'1' or not env.get(b'FB_APP_SECRET') or not env.get(b'FB_VERIFY_TOKEN'):raise RuntimeError('原事件接收配置不完整')
 if env.get(b'FB_MESSENGER_INBOX_ENABLED',b'0')!=b'0' or env.get(b'FB_MESSENGER_SEND_ENABLED',b'0')!=b'0':raise RuntimeError('私聊入库或对外发送开关已开启，停止安装')
 if env.get(b'BOUNDED_INVENTORY_ENABLED')!=b'0':raise RuntimeError('库存开关与预期不同，停止')
 config=run([NODE,'-e','const u=new URL(process.env.DATABASE_URL);console.log(JSON.stringify([u.hostname,u.port||"3306",u.pathname]))'],env={**os.environ,**{k.decode():v.decode() for k,v in env.items()}})
 host,port,name=json.loads(config)
 if host not in ['localhost','127.0.0.1'] or port!='3306' or name!='/'+DB:raise RuntimeError('数据库目标不符')
def atomic(src,dst):
 dst.parent.mkdir(parents=True,exist_ok=True)
 fd,tmp=tempfile.mkstemp(prefix='.chat-publish-',dir=dst.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(src.read_bytes());f.flush();os.fsync(f.fileno())
  os.chmod(tmp,0o644);os.replace(tmp,dst)
 finally:
  if os.path.exists(tmp):os.unlink(tmp)
def health(expected):
 for _ in range(20):
  try:
   with urllib.request.urlopen('http://127.0.0.1:8003/',timeout=2) as response:
    if response.status==200 and hashlib.sha256(response.read()).hexdigest()==expected:return
  except Exception:pass
  time.sleep(1)
 raise RuntimeError('ERP 页面检查失败')
def restart():subprocess.run(['systemctl','restart',SERVICE],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=40)
def stop():subprocess.run(['systemctl','stop',SERVICE],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=40)
def public_hashes():return {str(p.relative_to(PUBLIC)):sha(p) for p in PUBLIC.rglob('*') if p.is_file()}
def empty_chat():
 for name in ['chat_conversations','chat_messages','ai_handover_requests']:
  if sql('SELECT COUNT(*) FROM '+name)!='0':raise RuntimeError('客服数据已出现，停止安装：'+name)
def index_state():
 return sql("SELECT COUNT(DISTINCT INDEX_NAME) FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() AND INDEX_NAME IN ('chat_platform_identity_unique','chat_platform_message_unique')")
def verify_indexes():
 expected=[('chat_conversations','chat_platform_identity_unique','platform,platformId'),('chat_messages','chat_platform_message_unique','conversationId,platformMessageId')]
 for table,name,columns in expected:
  actual=sql("SELECT CONCAT(MIN(NON_UNIQUE),':',GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX SEPARATOR ',')) FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='"+table+"' AND INDEX_NAME='"+name+"'")
  if actual!='0:'+columns:raise RuntimeError('去重索引检查失败')
 for table,col in [('chat_conversations','platformId'),('chat_messages','platformMessageId')]:
  if sql("SELECT COLLATION_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='"+table+"' AND COLUMN_NAME='"+col+"'")!='utf8mb4_bin':raise RuntimeError('编号排序规则检查失败')
 for table,col in [('chat_conversations','createdAt'),('chat_conversations','lastMessageAt'),('chat_messages','createdAt')]:
  if sql("SELECT DATETIME_PRECISION FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='"+table+"' AND COLUMN_NAME='"+col+"'")!='3':raise RuntimeError('消息时间精度检查失败')
def field_state():return sql("SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='chat_conversations' AND COLUMN_NAME IN ('serviceStatus','serviceRevision','serviceNotes','serviceUpdatedBy','serviceUpdatedAt') ORDER BY COLUMN_NAME")
def verify_originals():
 for name,digest in BEFORE.items():
  p=ROOT/name
  if p.is_symlink() or not p.is_file() or sha(p)!=digest:raise RuntimeError('原源码不同：'+name)
 for name in set(AFTER)-set(BEFORE):
  if (ROOT/name).exists() or (ROOT/name).is_symlink():raise RuntimeError('新文件已存在：'+name)
def private_dir(p,prefix):
 if p.parent!=Path('/root') or not p.name.startswith(prefix) or p.is_symlink() or not p.is_dir() or p.stat().st_uid!=0 or p.stat().st_mode&0o077:raise RuntimeError('目录不符合要求')
def validate_stage(stage):
 private_dir(stage,'xintian-messenger-inbox-')
 for base in [stage/'public']:
  if base.is_symlink() or any(p.is_symlink() for p in base.rglob('*')):raise RuntimeError('准备资源含符号链接')
 m=json.loads((stage/'manifest.json').read_text())
 if m.get('kind')!='xintian-messenger-inbox-v1' or m['before']!=BEFORE or m['after']!=AFTER or m['migration_sha256']!=MIGRATION_HASH:raise RuntimeError('准备清单不匹配')
 for name,digest in AFTER.items():
  p=stage/name
  if p.is_symlink() or sha(p)!=digest:raise RuntimeError('新源码校验失败')
 if sha(stage/'migration.sql')!=MIGRATION_HASH or sha(stage/'index.mjs')!=m['backend_sha256']:raise RuntimeError('后端或迁移文件校验失败')
 actual={str(p.relative_to(stage/'public')):sha(p) for p in (stage/'public').rglob('*') if p.is_file()}
 if actual!=m['public'] or 'index.html' not in actual:raise RuntimeError('页面文件校验失败')
 return m

def restore_files(backup,state):
 for name in AFTER:
  dst=ROOT/name
  if name in BEFORE:atomic(backup/'originals'/name,dst)
  else:dst.unlink(missing_ok=True)
 atomic(backup/'index.js',BACKEND);atomic(backup/'index.html',PUBLIC/'index.html')
def rollback(backup):
 check_env(live_env())
 private_dir(backup,'xintian-messenger-inbox-backup-')
 state=json.loads((backup/'state.json').read_text())
 if sha(ENV)!=state['env_hash']:raise RuntimeError('环境配置已变化，停止回滚')
 for name,digest in state['installed'].items():
  if sha(ROOT/name)!=digest:raise RuntimeError('文件已变化，停止回滚：'+name)
 if sha(BACKEND)!=state['backend_new'] or sha(PUBLIC/'index.html')!=state['index_new']:raise RuntimeError('线上版本已变化，停止回滚')
 for name,digest in state['originals'].items():
  if sha(backup/'originals'/name)!=digest:raise RuntimeError('源码备份损坏')
 if sha(backup/'index.js')!=state['backend_old'] or sha(backup/'index.html')!=state['index_old']:raise RuntimeError('入口备份损坏')
 stop()
 try:
  restore_files(backup,state);restart();health(state['index_old'])
 except Exception:raise RuntimeError('回滚未完成，请保留备份并发回输出')
 print('旧版源码与页面已恢复；去重索引、时间精度及现有消息保留，未删除数据。')

def install(stage):
 m=validate_stage(stage);verify_originals()
 if PUBLIC.is_symlink() or BACKEND.is_symlink():raise RuntimeError('线上目录不符')
 env=live_env();check_env(env);empty_chat()
 if len(field_state().splitlines())!=5:raise RuntimeError('客服处理字段不完整')
 if index_state()!='0':raise RuntimeError('去重索引已存在或部分存在，停止重复安装')
 if sql("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('chat_conversations','chat_messages','ai_handover_requests') AND ENGINE='InnoDB'")!='3':raise RuntimeError('客服表引擎不符')
 others={name:service_state(name) for name in OTHER}
 old_public=public_hashes();old_backend=sha(BACKEND);env_hash=sha(ENV)
 for name,digest in m['public'].items():
  dst=PUBLIC/name
  if name!='index.html' and dst.exists() and sha(dst)!=digest:raise RuntimeError('同名页面资源冲突')
 backup=Path(tempfile.mkdtemp(prefix='xintian-messenger-inbox-backup-',dir='/root'))
 for name in BEFORE:
  dst=backup/'originals'/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,dst)
 shutil.copy2(BACKEND,backup/'index.js');shutil.copy2(PUBLIC/'index.html',backup/'index.html');shutil.copy2(Path(__file__),backup/'install.py')
 state={'env_hash':env_hash,'installed':AFTER,'originals':BEFORE,'backend_old':old_backend,'index_old':old_public['index.html'],'backend_new':m['backend_sha256'],'index_new':m['public']['index.html']}
 (backup/'state.json').write_text(json.dumps(state,indent=2))
 print('备份位置：'+str(backup),flush=True)
 stopped=False;changed=False
 try:
  stop();stopped=True
  verify_originals();empty_chat()
  if len(field_state().splitlines())!=5 or index_state()!='0' or sha(ENV)!=env_hash or sha(BACKEND)!=old_backend or public_hashes()!=old_public:raise RuntimeError('停止服务后检测到变更')
  dump=backup/'chat-before.sql'
  with dump.open('xb') as f:
   os.chmod(dump,0o600)
   subprocess.run(['mysqldump','--protocol=socket','--user=root','--single-transaction','--no-tablespaces',DB,'chat_conversations','chat_messages','ai_handover_requests'],stdout=f,stderr=subprocess.PIPE,check=True,timeout=40)
  if dump.stat().st_size<100:raise RuntimeError('数据库备份不完整')
  sql((stage/'migration.sql').read_text())
  verify_indexes()
  changed=True
  for name in AFTER:atomic(stage/name,ROOT/name)
  atomic(stage/'index.mjs',BACKEND)
  for name in m['public']:
   if name!='index.html' and not (PUBLIC/name).exists():atomic(stage/'public'/name,PUBLIC/name)
  atomic(stage/'public/index.html',PUBLIC/'index.html')
  restart();health(state['index_new'])
  if relevant(live_env())!=relevant(env) or sha(ENV)!=env_hash:raise RuntimeError('运行配置发生变化')
  if {name:service_state(name) for name in OTHER}!=others:raise RuntimeError('其他服务状态发生变化')
  print('Messenger 私聊接收代码及去重索引已安装，页面内容校验通过。')
  print('私聊入库及对外发送仍关闭，库存开关仍为 0。Meta 与上传配置保持原状，未发送消息或修改订单。')
  print('回滚命令：python3 '+str(backup/'install.py')+' rollback '+str(backup))
 except Exception as error:
  if stopped:
   # Stop the new process before restoring old code; never delete messages or remove the unique indexes.
   stop()
   if changed:restore_files(backup,state)
   restart();health(state['index_old'])
  raise RuntimeError('安装未完成，已恢复旧版运行文件；去重索引及时间精度如已更新将保留。原因：'+str(error))

if __name__=='__main__':
 try:
  if os.geteuid()!=0:raise RuntimeError('请以 root 执行')
  if len(sys.argv)!=3 or sys.argv[1] not in ['install','rollback']:raise RuntimeError('用法：python3 install.py install 准备目录；或 rollback 备份目录')
  (install if sys.argv[1]=='install' else rollback)(Path(sys.argv[2]))
 except Exception as error:
  print('操作停止：'+str(error));sys.exit(1)

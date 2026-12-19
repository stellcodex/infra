import { createCipheriv, createHash, createPublicKey, publicEncrypt, randomBytes, constants } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { createReadStream, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';

const LIMIT=96*1024*1024;
const PRODUCTION='production-postgres-backup-v1';
const b64=x=>x.toString('base64');
const digest=x=>createHash('sha256').update(x).digest();
export const canonical=o=>Buffer.from(JSON.stringify(Object.fromEntries(Object.keys(o).sort().map(k=>[k,o[k]]))));
export function seal(src, pubDer, fingerprint, arn, purpose) {
  if (!['synthetic-restore-rehearsal-v1',PRODUCTION].includes(purpose) || !/^arn:aws:kms:eu-north-1:[0-9]{12}:key\/[0-9a-f-]{36}$/.test(arn)) throw Error('Invalid envelope metadata');
  if (b64(digest(pubDer))!==fingerprint) throw Error('Unexpected wrapping public key');
  const pub=createPublicKey({key:pubDer,format:'der',type:'spki'});
  if (pub.asymmetricKeyType!=='rsa' || pub.asymmetricKeyDetails.modulusLength!==3072) throw Error('Expected RSA-3072');
  if (src.length<=5 || src.length>LIMIT || src.subarray(0,5).toString('ascii')!=='PGDMP') throw Error('Unexpected PostgreSQL archive');
  const key=randomBytes(32), nonce=randomBytes(12);
  const header={purpose,format:'pg-dump-custom',format_version:1,content_algorithm:'AES-256-GCM',wrapping_algorithm:'RSAES_OAEP_SHA_256',key_arn:arn,nonce_b64:b64(nonce)};
  try {
    const d=createCipheriv('aes-256-gcm',key,nonce);
    d.setAAD(canonical(header));
    const body=Buffer.concat([d.update(src),d.final(),d.getAuthTag()]);
    return canonical({header,wrapped_key_b64:b64(publicEncrypt({key:pub,padding:constants.RSA_PKCS1_OAEP_PADDING,oaepHash:'sha256'},key)),ciphertext_b64:b64(body)});
  } finally { key.fill(0); }
}
async function readLimited(stream) {
  const chunks=[];
  let total=0;
  for await (const chunk of stream) {
    total+=chunk.length;
    if (total>LIMIT) throw Error('Archive exceeded planned size limit');
    chunks.push(chunk);
  }
  const out=Buffer.concat(chunks,total);
  for (const chunk of chunks) chunk.fill(0);
  return out;
}
async function backup() {
  const {PGHOST,PGPORT,PGDATABASE,PGUSER,PGPASSWORD,WRAP_SPKI_B64,WRAP_SPKI_SHA256_B64,WRAP_KEY_ARN}=JSON.parse(process.env.ONEOFF_BACKUP_CONFIG || '{}');
  const PGSSLROOTCERT='/etc/ssl/certs/ca-certificates.crt';
  const ENVELOPE_PATH=process.env.ENVELOPE_PATH;
  if (!/^[a-z0-9-]+\.[a-z0-9.\-]+\.neon\.tech$/.test(PGHOST||'') || PGHOST.includes('-pooler.') ||
      PGPORT!=='5432' || PGDATABASE!=='stellcodex' || !/^stell_backup_oneoff_[a-z0-9]+$/.test(PGUSER||'') ||
      !PGPASSWORD || !PGSSLROOTCERT || !ENVELOPE_PATH) throw Error('Invalid isolated PostgreSQL configuration');
  const pg=spawn('/usr/lib/postgresql/17/bin/pg_dump',['--format=custom','--no-owner','--no-privileges','--lock-wait-timeout=5000','--no-password'],{
    env:{PATH:process.env.PATH,PGHOST,PGPORT,PGDATABASE,PGUSER,PGPASSWORD,PGSSLROOTCERT,
         PGSSLMODE:'verify-full',PGCONNECT_TIMEOUT:'10',PGOPTIONS:'-c default_transaction_read_only=on -c statement_timeout=120000'},
    stdio:['ignore','pipe','ignore']
  });
  const done=new Promise(resolve=>{pg.once('error',()=>resolve(false));pg.once('close',code=>resolve(code===0));});
  let src;
  try {
    src=await readLimited(pg.stdout);
    if (!await done) throw Error('Database export failed; no upload performed');
    const enc=seal(src,Buffer.from(WRAP_SPKI_B64,'base64'),WRAP_SPKI_SHA256_B64,WRAP_KEY_ARN,PRODUCTION);
    writeFileSync(ENVELOPE_PATH,enc,{flag:'wx',mode:0o600});
    console.log(JSON.stringify({sealed:true,ciphertext_bytes:enc.length,ciphertext_sha256_b64:b64(digest(enc))}));
  } finally {src?.fill(0); if (pg.exitCode===null) pg.kill();}
}
if (process.argv[1] && pathToFileURL(process.argv[1]).href===import.meta.url) {
  backup().catch(e=>{console.error(e.message);process.exitCode=1;});
}

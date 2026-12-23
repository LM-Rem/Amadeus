// Only generated colours/test tone; no repository movie, camera, screen or microphone input.
import {spawnSync} from 'node:child_process';
import {mkdtempSync,readFileSync,unlinkSync,rmdirSync,existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
export function syntheticMP4(){
  const dir=mkdtempSync(join(tmpdir(),'amadeus-147-')),path=join(dir,'synthetic-only.mp4');
  try{
    const c=spawnSync('ffmpeg',['-hide_banner','-v','error','-nostdin',
      '-f','lavfi','-i','color=c=red:s=160x90:r=12:d=1',
      '-f','lavfi','-i','color=c=blue:s=160x90:r=12:d=1',
      '-f','lavfi','-i','sine=frequency=440:sample_rate=16000:duration=2',
      '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[out]','-map','[out]','-map','2:a',
      '-c:v','libx264','-g','6','-pix_fmt','yuv420p','-threads','1','-c:a','aac',
      '-metadata','comment=synthetic-only-metadata-147','-movflags','+faststart',path],{encoding:'utf8',timeout:15000,windowsHide:true});
    if(c.error||c.status!==0)throw Error('Synthetic fixture requires local ffmpeg with lavfi/libx264/aac: '+(c.error?.message||c.stderr));
    return readFileSync(path);
  } finally{if(existsSync(path))unlinkSync(path);rmdirSync(dir);}
}


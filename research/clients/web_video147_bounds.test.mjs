import test from 'node:test';import assert from 'node:assert/strict';import {createRequire} from 'node:module';
import {syntheticMP4} from './web_video147_fixture.mjs';
const require=createRequire(import.meta.url),{mp4Header}=require('../../clients/live_ui/visual128.js');
const mp4=syntheticMP4();
test('bounded self-contained two-second AVC MP4 with AAC and metadata',()=>{
  assert.ok(mp4.includes(Buffer.from('synthetic-only-metadata-147')));
  assert.deepEqual(mp4Header(mp4,'video/mp4'),{width:160,height:90,duration:2});
});
test('wrong media, excessive declared duration/dimensions, size and unsupported encoding rejected before native playback',()=>{
  assert.throws(()=>mp4Header(mp4,'audio/mp4'));
  assert.throws(()=>mp4Header(new Uint8Array(24*1024*1024+1)));
  const edit=(tag,fn)=>{const b=Buffer.from(mp4),i=b.indexOf(tag);assert.ok(i>0);fn(b,i);assert.throws(()=>mp4Header(b));};
  edit('mvhd',(b,i)=>b.writeUInt32BE(121*b.readUInt32BE(i+16),i+20));
  edit('avcC',(b,i)=>b.write('xxxx',i,'ascii'));
  const b=Buffer.from(mp4),i=b.indexOf('avc1',b.indexOf('stsd'));b.writeUInt16BE(8192,i+28);assert.throws(()=>mp4Header(b));
  edit('url ',(b,i)=>b.writeUInt32BE(0,i+4));
  assert.throws(()=>mp4Header(mp4.subarray(0,mp4.length-5)));
});


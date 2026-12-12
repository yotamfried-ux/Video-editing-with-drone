
import { makeVideo } from './scripts/synthetic.mjs';
try {
  const file = 'D:/temp/test.mp4';
  console.log('Generating video to', file);
  makeVideo(file);
  console.log('Success!');
} catch (e) {
  console.error('Error:', e.message);
  console.error(e.stack);
}

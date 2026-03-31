const puppeteer = require('puppeteer');
const path = require('path');

// A1 Portrait: 594mm x 841mm
// At 150 DPI = 3508 x 4961 px (print quality)
// HTML is designed at 2376 x 3360 → use scale factor 2 for high-res output

const POSTER_WIDTH  = 2376;
const POSTER_HEIGHT = 3360;
const SCALE         = 2; // 2x = sharper output (~4752 x 6720 actual pixels)

(async () => {
  console.log('Launching browser...');
  const browser = await puppeteer.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox']
  });

  const page = await browser.newPage();

  await page.setViewport({
    width:  POSTER_WIDTH,
    height: POSTER_HEIGHT,
    deviceScaleFactor: SCALE
  });

  const filePath = path.resolve(__dirname, 'poster.html');
  console.log(`Loading: ${filePath}`);

  await page.goto(`file:///${filePath.replace(/\\/g, '/')}`, {
    waitUntil: 'networkidle0',
    timeout: 30000
  });

  // Wait for fonts to render
  await new Promise(r => setTimeout(r, 2000));

  const outputPath = path.resolve(__dirname, 'poster-a1.png');

  await page.screenshot({
    path: outputPath,
    clip: { x: 0, y: 0, width: POSTER_WIDTH, height: POSTER_HEIGHT },
    omitBackground: false
  });

  console.log(`Done! Saved to: ${outputPath}`);
  await browser.close();
})();

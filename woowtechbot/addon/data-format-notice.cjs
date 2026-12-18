'use strict';
const fs = require('node:fs');
const path = require('node:path');

// The format this image's server leaves the data folder in at its first start (`writes` in server/data-format.ts).
// The server this add-on shipped before leaves format 1 (older ones left no marker) and refuses to start on a newer one.
const WRITTEN_BY_THIS_SERVER = 2;

// null: no marker the server could read as a format (it reports an unreadable one itself, before it touches a file).
function formatOf(dataDir) {
  try {
    const marker = JSON.parse(fs.readFileSync(path.join(dataDir, 'data-format.json'), 'utf8').replace(/^﻿/, ''));
    return Number.isInteger(marker?.format) && marker.format >= 1 ? marker.format : null;
  } catch (error) {
    return error.code === 'ENOENT' ? 1 : null;
  }
}

// What to log before the server first starts on data that an earlier version of this add-on left, else nothing.
// It never stops the start: a folder that cannot be read is left to the server.
function dataFormatNotice(dataDir) {
  try {
    if (!fs.readdirSync(dataDir).length) return [];
    const format = formatOf(dataDir);
    if (format === null || format >= WRITTEN_BY_THIS_SERVER) return [];
  } catch {
    return [];
  }
  return [
    `data format: ${dataDir} was last used by an earlier version of this add-on. This version converts it when it starts, `
      + 'and earlier versions cannot read it afterwards (they refuse to start). The only way back is a Home Assistant backup '
      + 'taken before this update; see "Data and backups" in the add-on documentation.',
    `資料格式：${dataDir} 是這個外掛的舊版留下的資料。這個版本啟動時會把它轉成新格式，之後舊版無法讀取（會拒絕啟動）。`
      + '唯一的退路是更新前建立的 Home Assistant 備份；請看外掛說明文件的「資料與備份」。',
  ];
}

module.exports = { dataFormatNotice };

#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const MISP_DIR = path.join(ROOT, 'docs', 'mispronunciation');
const ENTRIES_PATH = path.join(MISP_DIR, 'entries.txt');
const INDEX_PATH = path.join(MISP_DIR, 'index.html');
const parser = require(path.join(MISP_DIR, 'parser.js'));

const entriesText = fs.readFileSync(ENTRIES_PATH, 'utf8');
const indexHtml = fs.readFileSync(INDEX_PATH, 'utf8');
const updated = parser.injectEntriesIntoIndex(indexHtml, entriesText);

if (updated !== indexHtml) {
	fs.writeFileSync(INDEX_PATH, updated, 'utf8');
	console.log('Updated docs/mispronunciation/index.html');
} else {
	console.log('docs/mispronunciation/index.html is already up to date');
}

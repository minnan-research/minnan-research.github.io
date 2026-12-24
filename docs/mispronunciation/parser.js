(function (root, factory) {
	if (typeof module === 'object' && module.exports) {
		module.exports = factory();
	} else {
		root.MispronunciationParser = factory();
	}
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
	'use strict';

	const AUDIO_EXT_RE = /\.(mp3|wav|ogg|m4a|flac|aac|webm)$/i;
	const TONE_MARKS = {
		'\u0301': '2', // acute
		'\u0300': '3', // grave
		'\u0302': '5', // circumflex
		'\u030C': '6', // caron
		'\u0304': '7', // macron
		'\u030D': '8', // vertical line above
		'\u030B': '9', // double acute
	};

	function escapeHtml(str) {
		return String(str)
			.replace(/&/g, '&amp;')
			.replace(/</g, '&lt;')
			.replace(/>/g, '&gt;')
			.replace(/"/g, '&quot;');
	}

	function escapeAttr(str) {
		return escapeHtml(str).replace(/'/g, '&#39;');
	}

	function normalizeAudioFilename(name) {
		const trimmed = String(name || '').trim();
		if (!trimmed) return '';
		if (AUDIO_EXT_RE.test(trimmed)) return trimmed;
		return trimmed + '.mp3';
	}

	function parseAudioSpec(spec) {
		const parts = String(spec || '')
			.split('+')
			.map((s) => normalizeAudioFilename(s))
			.filter(Boolean);
		return {
			href: parts[0] || '',
			hrefEx: parts[1] || '',
		};
	}

	function buildAnchorOpen(spec) {
		const { href, hrefEx } = parseAudioSpec(spec);
		if (!href) return '<a>';
		let attrs = `data-href="${escapeAttr(href)}"`;
		if (hrefEx) {
			attrs += ` data-href-ex="${escapeAttr(hrefEx)}"`;
		}
		return `<a ${attrs}>`;
	}

	function renderHighlight(spec, defaultColor) {
		let color = defaultColor;
		let body = spec;
		const colorMatch = body.match(/^([1-5]):([\s\S]*)$/);
		if (colorMatch) {
			color = Number(colorMatch[1]);
			body = colorMatch[2];
		}
		const pipeIdx = body.indexOf('|');
		if (pipeIdx !== -1) {
			const base = body.slice(0, pipeIdx);
			const rt = body.slice(pipeIdx + 1);
			return `<ruby><s-c${color}>${escapeHtml(base)}</s-c${color}><rt>${escapeHtml(rt)}</rt></ruby>`;
		}
		return `<s-c${color}>${escapeHtml(body)}</s-c${color}>`;
	}

	function renderHighlightsAndNotes(text, colorIdx) {
		let out = '';
		let i = 0;
		const len = text.length;
		while (i < len) {
			const ch = text[i];
			if (ch === '*') {
				const end = text.indexOf('*', i + 1);
				if (end !== -1 && end > i + 1) {
					out += renderHighlight(text.slice(i + 1, end), colorIdx);
					i = end + 1;
					continue;
				}
			}
			if (ch === '{') {
				const end = text.indexOf('}', i + 1);
				if (end !== -1) {
					out += `<span class="note">${escapeHtml(text.slice(i + 1, end))}</span>`;
					i = end + 1;
					continue;
				}
			}
			out += escapeHtml(ch);
			i += 1;
		}
		return out;
	}

	function findMatchingBracket(text, startIdx, openCh, closeCh) {
		let depth = 0;
		for (let i = startIdx; i < text.length; i += 1) {
			if (text[i] === openCh) depth += 1;
			else if (text[i] === closeCh) {
				depth -= 1;
				if (depth === 0) return i;
			}
		}
		return -1;
	}

	function renderWordToken(word, colorIdx) {
		let out = '';
		let i = 0;
		const len = word.length;
		while (i < len) {
			const ch = word[i];
			if (ch === '[') {
				const closeBracket = findMatchingBracket(word, i, '[', ']');
				if (closeBracket !== -1 && word[closeBracket + 1] === '(') {
					const closeParen = word.indexOf(')', closeBracket + 2);
					if (closeParen !== -1) {
						const inner = word.slice(i + 1, closeBracket);
						const audioSpec = word.slice(closeBracket + 2, closeParen);
						out += buildAnchorOpen(audioSpec) + renderHighlightsAndNotes(inner, colorIdx) + '</a>';
						i = closeParen + 1;
						continue;
					}
				}
			}
			if (ch === '*') {
				const end = word.indexOf('*', i + 1);
				if (end !== -1 && end > i + 1) {
					out += renderHighlight(word.slice(i + 1, end), colorIdx);
					i = end + 1;
					continue;
				}
			}
			if (ch === '{') {
				const end = word.indexOf('}', i + 1);
				if (end !== -1) {
					out += `<span class="note">${escapeHtml(word.slice(i + 1, end))}</span>`;
					i = end + 1;
					continue;
				}
			}
			out += escapeHtml(ch);
			i += 1;
		}
		return out;
	}

	function tokenizeComparisonLine(line) {
		const tokens = [];
		let buf = '';
		let i = 0;
		const len = line.length;

		function flushWord() {
			if (buf.length > 0) {
				tokens.push({ type: 'word', value: buf });
				buf = '';
			}
		}

		while (i < len) {
			const ch = line[i];

			// Keep [label](audio) intact even if audio filename contains spaces.
			if (ch === '[') {
				const closeBracket = findMatchingBracket(line, i, '[', ']');
				if (closeBracket !== -1 && line[closeBracket + 1] === '(') {
					const closeParen = line.indexOf(')', closeBracket + 2);
					if (closeParen !== -1) {
						buf += line.slice(i, closeParen + 1);
						i = closeParen + 1;
						continue;
					}
				}
			}

			// Keep {note} intact even if it contains spaces.
			if (ch === '{') {
				const end = line.indexOf('}', i + 1);
				if (end !== -1) {
					buf += line.slice(i, end + 1);
					i = end + 1;
					continue;
				}
			}

			// Keep *highlight* intact (including *字|音/音*).
			if (ch === '*') {
				const end = line.indexOf('*', i + 1);
				if (end !== -1 && end > i + 1) {
					buf += line.slice(i, end + 1);
					i = end + 1;
					continue;
				}
			}

			if (/\s/.test(ch)) {
				let j = i;
				while (j < len && /\s/.test(line[j])) j += 1;
				// Treat "/" as an operator only when surrounded by whitespace.
				if (j < len && line[j] === '/' && (j + 1 >= len || /\s/.test(line[j + 1]))) {
					flushWord();
					tokens.push({ type: 'op', value: '/' });
					i = j + 1;
					while (i < len && /\s/.test(line[i])) i += 1;
					continue;
				}
				flushWord();
				i = j;
				continue;
			}

			if (ch === '≠') {
				flushWord();
				tokens.push({ type: 'op', value: '≠' });
				i += 1;
				continue;
			}

			if (ch === '!' && line[i + 1] === '=') {
				flushWord();
				tokens.push({ type: 'op', value: '≠' });
				i += 2;
				continue;
			}

			if (ch === '=') {
				flushWord();
				tokens.push({ type: 'op', value: '=' });
				i += 1;
				continue;
			}

			buf += ch;
			i += 1;
		}
		flushWord();
		return tokens;
	}

	function renderComparisonLine(line) {
		const tokens = tokenizeComparisonLine(line);
		const groups = [];
		let cur = { op: null, colorIdx: 1, words: [] };
		let colorIdx = 1;

		for (const tok of tokens) {
			if (tok.type === 'op') {
				if (cur.words.length > 0 || cur.op !== null) {
					groups.push(cur);
				}
				if (tok.value !== '=') {
					colorIdx = Math.min(5, colorIdx + 1);
				}
				cur = { op: tok.value, colorIdx, words: [] };
			} else {
				cur.words.push(tok.value);
			}
		}
		if (cur.words.length > 0 || cur.op !== null) {
			groups.push(cur);
		}

		return groups
			.map((g, gi) => {
				let inner = '';
				if (g.op === '=') {
					inner += '<s-eq>=</s-eq>';
				} else if (g.op === '/') {
					inner += '<s-neq>/</s-neq>';
				} else if (g.op) {
					inner += '<s-neq>≠</s-neq>';
				}
				inner += g.words
					.map((w, wi) => {
						const rendered = renderWordToken(w, g.colorIdx);
						return wi < g.words.length - 1
							? `<s-w class="sp">${rendered}</s-w> `
							: `<s-w>${rendered}</s-w>`;
					})
					.join('');
				return `${gi > 0 ? '<wbr>' : ''}<s-g>${inner}</s-g>`;
			})
			.join('');
	}

	function renderDescLine(line) {
		let out = '';
		let i = 0;
		const len = line.length;

		while (i < len) {
			const ch = line[i];

			if (ch === '[') {
				const closeBracket = findMatchingBracket(line, i, '[', ']');
				if (closeBracket !== -1 && line[closeBracket + 1] === '(') {
					const closeParen = line.indexOf(')', closeBracket + 2);
					if (closeParen !== -1) {
						const label = line.slice(i + 1, closeBracket);
						const audioSpec = line.slice(closeBracket + 2, closeParen);
						out += buildAnchorOpen(audioSpec) + escapeHtml(label) + '</a>';
						i = closeParen + 1;
						continue;
					}
				}
			}

			if (ch === '{') {
				const end = line.indexOf('}', i + 1);
				if (end !== -1) {
					const inner = line.slice(i + 1, end);
					const pipeIdx = inner.indexOf('|');
					if (pipeIdx !== -1) {
						out += `<ruby>${escapeHtml(inner.slice(0, pipeIdx))}<rt>${escapeHtml(inner.slice(pipeIdx + 1))}</rt></ruby>`;
					} else {
						out += `<span class="note">${escapeHtml(inner)}</span>`;
					}
					i = end + 1;
					continue;
				}
			}

			if (ch === '*' && line[i + 1] === '*') {
				const end = line.indexOf('**', i + 2);
				if (end !== -1) {
					out += `<strong>${escapeHtml(line.slice(i + 2, end))}</strong>`;
					i = end + 2;
					continue;
				}
			}

			if (ch === '~') {
				const end = line.indexOf('~', i + 1);
				if (end !== -1 && end > i + 1) {
					out += `<small>${escapeHtml(line.slice(i + 1, end))}</small>`;
					i = end + 1;
					continue;
				}
			}

			out += escapeHtml(ch);
			i += 1;
		}
		return out;
	}

	function renderEntryHtml(entryRaw) {
		const lines = String(entryRaw || '').replace(/\r\n?/g, '\n').split('\n');
		const paragraphs = [];
		let curComp = [];
		let curDesc = [];

		function flushComp() {
			if (curComp.length > 0) {
				paragraphs.push(`<p>${curComp.map(renderComparisonLine).join('<br>')}</p>`);
				curComp = [];
			}
		}

		function flushDesc() {
			if (curDesc.length > 0) {
				paragraphs.push(`<p class="desc">${curDesc.map(renderDescLine).join('<br>')}</p>`);
				curDesc = [];
			}
		}

		for (const rawLine of lines) {
			const trimmed = rawLine.trim();
			if (!trimmed) continue;
			if (trimmed.startsWith('# ')) continue;
			if (trimmed === '---') {
				flushComp();
				flushDesc();
				continue;
			}
			if (trimmed === '>' || trimmed.startsWith('> ')) {
				flushComp();
				curDesc.push(trimmed === '>' ? '' : trimmed.slice(2));
				continue;
			}
			flushDesc();
			curComp.push(trimmed);
		}
		flushComp();
		flushDesc();

		if (paragraphs.length === 0) return '';
		return `<div>\n${paragraphs.join('\n')}\n</div>`;
	}

	function parseEntries(text) {
		const normalized = String(text || '').replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
		const rawBlocks = normalized.split(/\n[ \t]*(?:\n[ \t]*)+/);
		const result = [];
		let currentSection = '';

		for (const rawBlock of rawBlocks) {
			const lines = rawBlock.split('\n').map((l) => l.trimEnd());
			// Ignore wholly empty blocks
			if (!lines.some((l) => l.trim().length > 0)) continue;

			let idx = 0;
			// Consume any leading section comment lines even if adjacent to an entry
			while (idx < lines.length && lines[idx].trim().startsWith('# ')) {
				const rawComment = lines[idx].trim();
				const title = rawComment.slice(2).trim();
				currentSection = title;
				result.push({
					type: 'section',
					title,
					raw: rawComment,
				});
				idx += 1;
			}

			const rest = lines.slice(idx).join('\n').trim();
			if (rest) {
				result.push({
					type: 'entry',
					section: currentSection,
					raw: rest,
					html: renderEntryHtml(rest),
				});
			}
		}
		return result;
	}

	function renderEntriesHtml(text) {
		const blocks = parseEntries(text);
		return blocks
			.filter((b) => b.type === 'entry' && b.html)
			.map((b) => b.html)
			.join('\n');
	}

	function serializeBlocks(blocks) {
		const out = [];
		for (let i = 0; i < blocks.length; i += 1) {
			const b = blocks[i];
			const raw = String(b.raw || '').trim();
			if (!raw) continue;
			if (b.type === 'section') {
				if (out.length > 0) out.push('');
				out.push(raw.startsWith('# ') ? raw : `# ${raw}`);
			} else {
				if (out.length > 0) {
					out.push('');
				}
				out.push(raw);
			}
		}
		return out.join('\n') + '\n';
	}

	function tailoToNumeric(tailo) {
		if (!tailo) return '';
		// Use primary reading before "/"
		let s = String(tailo).split('/')[0].trim().toLowerCase();
		// Normalize POJ o-dot-right to Tailo oo
		s = s.replace(/o\u0358/g, 'oo').replace(/ō\u0358/g, 'ōo').replace(/ó\u0358/g, 'óo').replace(/ò\u0358/g, 'òo').replace(/ô\u0358/g, 'ôo').replace(/o̍\u0358/g, 'o̍o');
		// Strip sentence punctuation
		s = s.replace(/[.,!?;:"'“”‘’()（）\[\]【】「」『』。，、！？；：—…]+/g, ' ').trim();
		// Split keeping hyphen separators (including -- neutral tone marker) and spaces
		const parts = s.split(/(-+|\s+)/);
		const converted = parts.map((part) => {
			if (!part) return '';
			if (/^-+$/.test(part)) return part;
			if (/^\s+$/.test(part)) return ' ';
			const nfd = part.normalize('NFD');
			let tone = '';
			for (const ch of nfd) {
				if (TONE_MARKS[ch]) {
					tone = TONE_MARKS[ch];
				}
			}
			const base = nfd.replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]/g, '');
			if (!base) return '';
			// Avoid duplicating tone digit if input already had one
			if (/[1-9]$/.test(base)) return base;
			return base + tone;
		});
		return converted
			.join('')
			.replace(/\s+/g, ' ')
			.replace(/\s*-\s*/g, (m) => m.trim())
			.replace(/^-+|-+$/g, '')
			.trim();
	}

	const ENTRIES_START = '<!-- ENTRIES_START -->';
	const ENTRIES_END = '<!-- ENTRIES_END -->';

	function injectEntriesIntoIndex(indexHtml, entriesText) {
		const src = String(indexHtml || '');
		const startIdx = src.indexOf(ENTRIES_START);
		if (startIdx === -1) {
			throw new Error(`Missing marker ${ENTRIES_START} in index.html`);
		}
		const endIdx = src.indexOf(ENTRIES_END);
		if (endIdx === -1) {
			throw new Error(`Missing marker ${ENTRIES_END} in index.html`);
		}
		if (endIdx < startIdx) {
			throw new Error(`Marker ${ENTRIES_END} appears before ${ENTRIES_START} in index.html`);
		}
		const contentStart = startIdx + ENTRIES_START.length;
		const rendered = renderEntriesHtml(entriesText);
		return src.slice(0, contentStart) + '\n' + rendered + '\n' + src.slice(endIdx);
	}

	return {
		ENTRIES_START,
		ENTRIES_END,
		escapeHtml,
		normalizeAudioFilename,
		parseAudioSpec,
		tokenizeComparisonLine,
		renderComparisonLine,
		renderDescLine,
		renderEntryHtml,
		parseEntries,
		renderEntriesHtml,
		injectEntriesIntoIndex,
		serializeBlocks,
		tailoToNumeric,
	};
});

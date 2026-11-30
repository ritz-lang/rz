// reference_tokens.mjs: write each case's .tokens from its .js with acorn.
//
//   npm install acorn@8.14.0      (in this directory or a parent)
//   node reference_tokens.mjs .
//
// The .tokens files are checked in: a test host needs no node. This script
// is how they were made, and how to remake them after changing a .js case.
// It refuses a token it has no TokenKind for, so a corpus kind can never
// silently fall through.

import * as acorn from 'acorn';
import { readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const dir = process.argv[2] ?? '.';

const RESERVED = new Map([
  ['break', 'Break'], ['case', 'Case'], ['catch', 'Catch'], ['class', 'Class'],
  ['const', 'Const'], ['continue', 'Continue'], ['debugger', 'Debugger'],
  ['default', 'Default'], ['delete', 'Delete'], ['do', 'Do'], ['else', 'Else'],
  ['enum', 'Enum'], ['export', 'Export'], ['extends', 'Extends'], ['false', 'False'],
  ['finally', 'Finally'], ['for', 'For'], ['function', 'Function'], ['if', 'If'],
  ['import', 'Import'], ['in', 'In'], ['instanceof', 'Instanceof'], ['new', 'New'],
  ['null', 'Null'], ['return', 'Return'], ['super', 'Super'], ['switch', 'Switch'],
  ['this', 'This'], ['throw', 'Throw'], ['true', 'True'], ['try', 'Try'],
  ['typeof', 'Typeof'], ['var', 'Var'], ['void', 'Void'], ['while', 'While'],
  ['with', 'With'],
]);

const PUNCT = new Map([
  ['{', 'LBrace'], ['}', 'RBrace'], ['(', 'LParen'], [')', 'RParen'],
  ['[', 'LBracket'], [']', 'RBracket'], ['.', 'Dot'], ['...', 'Ellipsis'],
  [';', 'Semicolon'], [',', 'Comma'], [':', 'Colon'], ['?', 'Question'],
  ['?.', 'QuestionDot'], ['=>', 'Arrow'], ['=', 'Assign'], ['+=', 'AssignAdd'],
  ['-=', 'AssignSub'], ['*=', 'AssignMul'], ['/=', 'AssignDiv'], ['%=', 'AssignMod'],
  ['**=', 'AssignExp'], ['<<=', 'AssignShl'], ['>>=', 'AssignShr'],
  ['>>>=', 'AssignShrUnsigned'], ['&=', 'AssignBitAnd'], ['|=', 'AssignBitOr'],
  ['^=', 'AssignBitXor'], ['&&=', 'AssignLogicalAnd'], ['||=', 'AssignLogicalOr'],
  ['??=', 'AssignNullish'], ['++', 'Inc'], ['--', 'Dec'], ['||', 'LogicalOr'],
  ['&&', 'LogicalAnd'], ['??', 'Nullish'], ['|', 'BitOr'], ['^', 'BitXor'],
  ['&', 'BitAnd'], ['==', 'Equal'], ['!=', 'NotEqual'], ['===', 'StrictEqual'],
  ['!==', 'StrictNotEqual'], ['<', 'Less'], ['<=', 'LessEqual'], ['>', 'Greater'],
  ['>=', 'GreaterEqual'], ['<<', 'ShiftLeft'], ['>>', 'ShiftRight'],
  ['>>>', 'ShiftRightUnsigned'], ['+', 'Add'], ['-', 'Sub'], ['*', 'Mul'],
  ['/', 'Slash'], ['%', 'Mod'], ['**', 'Exp'], ['!', 'Not'], ['~', 'BitNot'],
]);

function escapeText(text) {
  return text
    .replace(/\\/g, '\\\\')
    .replace(/\t/g, '\\t')
    .replace(/\n/g, '\\n')
    .replace(/\r/g, '\\r');
}

function kindOf(tok, source) {
  const label = tok.type.label;
  const text = source.slice(tok.start, tok.end);
  if (label === 'eof') return 'Eof';
  // acorn's tokenizer leaves `enum` as a name (it is not in its keyword
  // token set); ES2024 reserves it in every mode, so the raw spelling
  // promotes it. An escaped spelling (`enum`) is an Identifier.
  if (label === 'name') return RESERVED.has(text) ? RESERVED.get(text) : 'Identifier';
  if (label === 'privateId') return 'PrivateIdentifier';
  if (label === 'num') return text.endsWith('n') ? 'BigInt' : 'Number';
  if (label === 'string') return 'String';
  if (label === 'regexp') return 'Regex';
  if (label === 'template') throw new Error('a template chunk outside a template');
  if (RESERVED.has(label)) return RESERVED.get(label);
  if (PUNCT.has(text)) return PUNCT.get(text);
  throw new Error(`no TokenKind for ${JSON.stringify(label)} ${JSON.stringify(text)}`);
}

function tokenize(source) {
  const tokenizer = acorn.tokenizer(source, {
    ecmaVersion: 'latest',
    sourceType: 'script',
    locations: true,
  });
  const raw = [];
  for (;;) {
    const tok = tokenizer.getToken();
    raw.push(tok);
    if (tok.type.label === 'eof') break;
  }

  const out = [];
  let previousEndLine = null;
  let i = 0;
  while (i < raw.length) {
    const tok = raw[i];
    const label = tok.type.label;
    const template = i + 2 < raw.length && raw[i + 1].type.label === 'template'
      ? raw[i + 1] : null;
    const after = template ? raw[i + 2] : null;
    let kind = null;
    let last = tok;
    let text = null;
    if (template && label === '`' && after.type.label === '${') {
      kind = 'TemplateHead';
      last = after;
      text = source.slice(tok.start, after.end);
    } else if (template && label === '`' && after.type.label === '`') {
      kind = 'NoSubstitutionTemplate';
      last = after;
      text = source.slice(tok.start, after.end);
    } else if (template && label === '}' && after.type.label === '${') {
      kind = 'TemplateMiddle';
      last = after;
      text = source.slice(tok.start, after.end);
    } else if (template && label === '}' && after.type.label === '`') {
      kind = 'TemplateTail';
      last = after;
      text = source.slice(tok.start, after.end);
    }

    if (kind === null) {
      kind = kindOf(tok, source);
      text = source.slice(tok.start, tok.end);
    }

    const newlineBefore = previousEndLine !== null && tok.loc.start.line > previousEndLine;
    out.push(`${kind}\t${tok.loc.start.line}:${tok.loc.start.column}\t${escapeText(text)}\t${newlineBefore ? 1 : 0}`);
    previousEndLine = last.loc.end.line;
    i = last === tok ? i + 1 : i + 3;
  }
  return out;
}

const names = readdirSync(dir).filter((name) => name.endsWith('.js')).sort();
if (names.length === 0) {
  console.error(`no .js cases in ${dir}`);
  process.exit(1);
}
for (const name of names) {
  const source = readFileSync(join(dir, name), 'utf8');
  const lines = tokenize(source);
  const base = name.slice(0, -3);
  const header = `# acorn 8.14.0 on node ${process.version}: ${name}; see README.md\n`;
  writeFileSync(join(dir, `${base}.tokens`), header + lines.join('\n') + '\n');
  console.log(`${base}.tokens\t${lines.length} tokens`);
}

import test from 'node:test';
import assert from 'node:assert/strict';
import {numberValue,numericColumns,sortRows,csvResult,safeLink,readLimited} from '../results.js';
const literal=value=>({type:'literal',value});
const integer=value=>({...literal(value),datatype:'http://www.w3.org/2001/XMLSchema#integer'});
test('numeric results sort numerically, with unbound values distinct from zero',()=>{
  const rows=[{n:integer('10')},{},{n:integer('2')},{n:integer('0')}];
  assert.deepEqual(sortRows(rows,'n').map(r=>r.n?.value),['0','2','10',undefined]);
  assert.deepEqual(sortRows(rows,'n',false).map(r=>r.n?.value),['10','2','0',undefined]);
  assert.equal(rows[0].n.value,'10');
});
test('charts accept finite RDF numbers, exclude strings and non-finite values',()=>{
  assert.equal(numberValue(literal('5')),null);
  assert.equal(numberValue(integer('NaN')),null);
  assert.equal(numberValue(integer('-2')),-2);
  assert.deepEqual(numericColumns(['n','label'],[{n:integer('2'),label:literal('one')},{label:literal('two')}]),['n']);
});
test('CSV escapes quotes/newlines and distinguishes unbound from quoted empty values',()=>{
  const csv=csvResult(['a','b'],[{a:literal('')},{a:literal('ç, "x"\nnext'),b:literal('value')}]);
  assert.equal(csv,'"a","b"\r\n"",\r\n"ç, ""x""\nnext","value"\r\n');
});
test('only HTTP(S) RDF terms become links',()=>{
  assert.equal(safeLink('javascript:alert(1)'),null);
  assert.equal(safeLink('data:text/html,test'),null);
  assert.equal(safeLink('https://example.org/data/1'),'https://example.org/data/1');
});
test('streaming limit rejects oversized responses and retains Unicode',async()=>{
  assert.equal(await readLimited(new Response('ç😀')),'ç😀');
  await assert.rejects(()=>readLimited(new Response('too large'),3),/exceeds/);
});

test('unbound variable names never resolve to JavaScript object properties',()=>{
  assert.deepEqual(numericColumns(['constructor'],[{}]),[]);
  assert.equal(csvResult(['constructor'],[{}]),'"constructor"\r\n\r\n');
  assert.deepEqual(sortRows([{},{}],'__proto__'),[{},{}]);
});

export function binding(row,key) { return Object.hasOwn(row,key) ? row[key] : undefined; }
const numericTypes = new Set(['integer','decimal','float','double','int','long','short','byte','nonNegativeInteger','positiveInteger','nonPositiveInteger','negativeInteger','unsignedLong','unsignedInt','unsignedShort','unsignedByte']);
export function numberValue(term) {
  if (!term || !term.datatype?.startsWith('http://www.w3.org/2001/XMLSchema#') || !numericTypes.has(term.datatype.split('#')[1])) return null;
  const n = Number(term.value);
  return term.value.trim() !== '' && Number.isFinite(n) ? n : null;
}
export function numericColumns(vars, rows) {
  return vars.filter(key => rows.some(row => numberValue(binding(row,key)) !== null) && rows.every(row => !binding(row,key) || numberValue(binding(row,key)) !== null));
}
export function sortRows(rows, key, ascending = true) {
  return [...rows].sort((rowA,rowB) => {
    const a=binding(rowA,key), b=binding(rowB,key);
    if (!a || !b) return !a && !b ? 0 : !a ? 1 : -1;
    const x=numberValue(a), y=numberValue(b);
    const order=x!==null && y!==null ? x-y : a.value.localeCompare(b.value, undefined, {numeric:false});
    return ascending ? order : -order;
  });
}
export function csvResult(vars, rows) {
  const field = value => '"'+String(value).replaceAll('"','""')+'"';
  return [vars.map(field).join(','), ...rows.map(row => vars.map(key => binding(row,key) ? field(binding(row,key).value) : '').join(','))].join('\r\n')+'\r\n';
}
export function safeLink(value) {
  try { const url=new URL(value); return ['http:','https:'].includes(url.protocol) ? url.href : null; } catch { return null; }
}
export async function readLimited(response, limit=10*1024*1024) {
  const reader=response.body.getReader();let size=0;const parts=[];
  try {
    while (true) { const {done,value}=await reader.read(); if(done) break;
      size+=value.byteLength;
      if(size>limit) { await reader.cancel(); throw new Error('Result exceeds 10 MiB. Narrow the query or add a LIMIT; no partial result is displayed.'); }
      parts.push(value);
    }
  } finally { reader.releaseLock(); }
  const joined=new Uint8Array(size);let offset=0;
  for(const part of parts) { joined.set(part,offset);offset+=part.byteLength; }
  return new TextDecoder('utf-8',{fatal:true}).decode(joined);
}

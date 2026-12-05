import {binding,numberValue,numericColumns,sortRows,csvResult,safeLink,readLimited} from './results.js';
const $ = id => document.getElementById(id);
const PAGE_SIZE=25, DISPLAY_LIMIT=10000;
let examples=[],result=null,ordered=[],page=0,sortKey=null,ascending=true,active=null;
function node(tag,text,className) { const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el; }
function notice(text,tone='') { $('notice').textContent=text;$('notice').className='notice '+tone; }
async function resource(url) { const r=await fetch(url,{cache:'no-store'});if(!r.ok)throw new Error(`Could not load ${url} (HTTP ${r.status})`);return r; }
function detail(list,label,value) { list.append(node('dt',label),node('dd',value??'Not supplied')); }
function showSources(data) {
  for(const name of ['cowrie','opencanary']) {
    const source=data[name], list=$(name+'-details');list.replaceChildren();
    const synthetic=source.data_origin==='synthetic';
    $(name+'-origin').textContent=synthetic ? 'Synthetic demonstration data' : 'Captured data · restored database snapshot';
    detail(list,'Deployment',source.deployment_iri);
    if(source.captured_at)detail(list,'Snapshot exported',new Date(source.captured_at).toLocaleString());
    else detail(list,'Data origin',synthetic ? 'Artificial fixture' : source.kind);
    if(source.authentication_count!==undefined)detail(list,'Attempts at startup',String(source.authentication_count));
    if(source.postgres_major)detail(list,'PostgreSQL',String(source.postgres_major));
  }
}
async function health() {
  $('refresh').disabled=true;
  await Promise.all(['cowrie','opencanary'].map(async name => {
    const badge=$(name+'-health');badge.textContent='Checking…';badge.className='badge';
    const endpoint=name==='cowrie'?'http://cowrie-ontop:8380/sparql':'http://opencanary-fuseki:3030/ds/sparql';
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),8000);
    try {
      const r=await fetch('/api/sparql',{method:'POST',headers:{'Content-Type':'application/sparql-query','Accept':'application/sparql-results+json'},body:`ASK { SERVICE <${endpoint}> { } }`,signal:controller.signal});
      if(!r.ok || (await r.json()).boolean!==true)throw new Error('Unavailable');
      badge.textContent='Connected';badge.className='badge online';
    } catch { badge.textContent='Unavailable';badge.className='badge offline'; }
    finally { clearTimeout(timer); }
  }));
  $('refresh').disabled=false;
}
async function loadExample(focus=true) {
  const example=examples.find(item=>item.id===$('examples').value);if(!example)return;
  try {
    $('query').value=await (await resource('/examples/'+example.file)).text();
    $('example-description').textContent=example.description;
    if(focus)$('query').focus();
  } catch(error) { notice(error.message,'error'); }
}
function tab(view) {
  for(const id of ['table','chart','raw']) { $(id+'-view').hidden=id!==view;$(id+'-tab').setAttribute('aria-selected',String(id===view)); }
  $('pagination').hidden=view!=='table'||result?.kind!=='select'||ordered.length===0;
  if(view==='chart')renderChart();
}
function clearResult() {
  result=null;ordered=[];page=0;sortKey=null;
  $('table-tab').textContent='Table';$('chart-tab').disabled=true;$('raw-tab').disabled=true;
  $('download').disabled=true;$('csv').disabled=true;$('result-meta').textContent='';
  $('table-view').replaceChildren(node('div','Waiting for query results…','empty-state'));
  $('raw').textContent='';$('chart').replaceChildren();tab('table');
}
function cell(term) {
  const td=node('td');
  if(!term) { td.append(node('span','Unbound','unbound'));return td; }
  td.title=[term.type,term.datatype,term['xml:lang']?`language: ${term['xml:lang']}`:null].filter(Boolean).join(' · ');
  if(term.value==='')td.append(node('span','"" (empty string)','empty-value'));
  else if(term.type==='uri'&&safeLink(term.value)) { const a=node('a',term.value);a.href=safeLink(term.value);a.target='_blank';a.rel='noopener noreferrer';td.append(a); }
  else td.append(node('span',term.type==='bnode'?'_:'+term.value:term.value,'term-literal'));
  return td;
}
function renderTable() {
  const view=$('table-view');view.replaceChildren();
  if(!ordered.length) { view.append(node('div','Query completed with no matching rows.','empty-state'));$('pagination').hidden=true;return; }
  if(!result.vars.length){view.append(node('div',`${ordered.length} empty solution binding(s); no variables projected.`,'empty-state'));$('pagination').hidden=true;return;}
  const scroll=node('div',undefined,'table-scroll'),table=node('table'),head=node('thead'),hr=node('tr');
  for(const key of result.vars) {
    const th=node('th'), button=node('button',key+(sortKey===key?(ascending?' ↑':' ↓'):''));
    th.scope='col';if(sortKey===key)th.setAttribute('aria-sort',ascending?'ascending':'descending');
    button.addEventListener('click',()=>{ascending=sortKey===key?!ascending:true;sortKey=key;ordered=sortRows(result.rows,key,ascending).slice(0,DISPLAY_LIMIT);page=0;renderTable();});
    th.append(button);hr.append(th);
  }
  head.append(hr);table.append(head);const body=node('tbody');
  for(const row of ordered.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE)) { const tr=node('tr');for(const key of result.vars)tr.append(cell(binding(row,key)));body.append(tr); }
  table.append(body);scroll.append(table);view.append(scroll);
  $('page-status').textContent=`Rows ${page*PAGE_SIZE+1}–${Math.min((page+1)*PAGE_SIZE,ordered.length)} of ${ordered.length.toLocaleString()}${result.rows.length>DISPLAY_LIMIT?' displayed · full result available in downloads':''}`;
  $('previous').disabled=page===0;$('next').disabled=(page+1)*PAGE_SIZE>=ordered.length;
  $('pagination').hidden=false;
}
function option(select,key) { const item=node('option',key);item.value=key;select.append(item); }
function renderResult() {
  $('raw-tab').disabled=false;$('download').disabled=false;
  $('raw').textContent=result.kind==='graph'?result.raw:JSON.stringify(result.data,null,2);
  $('download').textContent=result.kind==='graph'?'Download Turtle':'Download JSON';
  if(result.kind==='select') {
    $('results-title').textContent=result.rows.length?'Query results':'No matching rows';
    $('result-meta').textContent=`SELECT · ${result.rows.length.toLocaleString()} ${result.rows.length===1?'row':'rows'} · ${result.seconds} s`;
    $('csv').disabled=false;ordered=result.rows.slice(0,DISPLAY_LIMIT);renderTable();
    const numeric=numericColumns(result.vars,result.rows);
    $('category').replaceChildren();$('metric').replaceChildren();
    for(const key of result.vars)option($('category'),key);
    for(const key of numeric)option($('metric'),key);
    if(result.vars.includes('source'))$('category').value='source';
    if(numeric.includes('attempts'))$('metric').value='attempts';
    $('chart-tab').disabled=!numeric.length||!result.rows.length;
    if(result.rows.length>DISPLAY_LIMIT)notice(`Completed in ${result.seconds} s. Table display is limited to ${DISPLAY_LIMIT.toLocaleString()} rows; downloads contain all returned rows.`,'success');
    else notice(`Completed in ${result.seconds} s. Unbound values and recorded empty strings are shown separately.`,'success');
  } else if(result.kind==='ask') {
    $('results-title').textContent='Boolean answer';$('table-tab').textContent='Answer';
    const answer=node('div',result.data.boolean?'True':'False','boolean-result');answer.append(node('small','ASK query result'));
    $('table-view').replaceChildren(answer);$('result-meta').textContent=`ASK · ${result.seconds} s`;
    notice(`Completed in ${result.seconds} s.`,'success');
  } else {
    $('results-title').textContent='RDF graph';$('table-tab').textContent='RDF';
    const pre=node('pre',result.raw.trim()?result.raw:'Empty RDF graph (no triples returned).');$('table-view').replaceChildren(pre);$('result-meta').textContent=`Turtle · ${result.seconds} s`;
    notice(`Completed in ${result.seconds} s. Download Turtle to retain the graph.`,'success');
  }
  tab('table');
}
async function run() {
  if(active)return;
  const query=$('query').value.trim();if(!query){notice('Enter a SPARQL query first.','error');return;}
  clearResult();$('run').disabled=true;$('run').textContent='Running…';$('cancel').disabled=false;
  const controller=new AbortController();active=controller;let timeout=false;
  const timer=setTimeout(()=>{timeout=true;controller.abort();},30000),start=performance.now();
  notice('Executing query through the federation coordinator…');$('results-title').textContent='Query running';
  try {
    const response=await fetch('/api/sparql',{method:'POST',headers:{'Content-Type':'application/sparql-query','Accept':'application/sparql-results+json, text/turtle;q=0.9'},body:query,signal:controller.signal});
    const raw=await readLimited(response),type=(response.headers.get('Content-Type')||'').split(';')[0].trim();
    if(!response.ok) {
      const detail=type==='text/html'?'':raw.slice(0,2500);
      const body=response.status>=500?'A source or the coordinator could not complete the query. Check connections.'+(detail?'\n\nDetails: '+detail:''):detail;
      throw new Error(`HTTP ${response.status}: ${body}`);
    }
    const seconds=((performance.now()-start)/1000).toFixed(2);
    if(type==='application/sparql-results+json') {
      const data=JSON.parse(raw);
      if(typeof data.boolean==='boolean')result={kind:'ask',data,raw,seconds};
      else if(Array.isArray(data.head?.vars)&&Array.isArray(data.results?.bindings))result={kind:'select',data,raw,seconds,vars:data.head.vars,rows:data.results.bindings};
      else throw new Error('The endpoint returned an invalid SPARQL result.');
    } else if(type==='text/turtle')result={kind:'graph',raw,seconds};
    else throw new Error('Unsupported response format: '+type);
    renderResult();
  } catch(error) {
    const message=controller.signal.aborted?(timeout?'Request timed out after 30 seconds. Narrow the query or add a LIMIT.':'Browser request cancelled. Backend processing may continue.'):error.message;
    notice(message,controller.signal.aborted&&!timeout?'':'error');$('results-title').textContent='No new result';
    $('table-view').replaceChildren(node('div','The request did not produce a result.','empty-state'));
  } finally {clearTimeout(timer);active=null;$('run').disabled=false;$('run').textContent='Run query';$('cancel').disabled=true;}
}
function svgNode(tag,attributes,text) { const el=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [key,value]of Object.entries(attributes))el.setAttribute(key,String(value));if(text!==undefined)el.textContent=text;return el; }
function renderChart() {
  if(result?.kind!=='select')return;
  const category=$('category').value,metric=$('metric').value;
  const rows=(sortKey?sortRows(result.rows,sortKey,ascending):result.rows).slice(0,100);
  const points=rows.filter(row=>numberValue(binding(row,metric))!==null);
  $('chart').replaceChildren();
  $('chart-caption').textContent=`Each bar is one result row · ${metric} by ${category}. No additional aggregation.${result.rows.length>100?' Only the first 100 rows are charted.':''}${points.length<rows.length?' Rows with unbound numeric values are omitted.':''}`;
  if(!points.length){$('chart').append(node('p','No finite numeric values to chart.','muted'));return;}
  const values=points.map(row=>numberValue(binding(row,metric))),low=Math.min(0,...values),high=Math.max(0,...values),range=high-low||1;
  const width=900,left=220,right=90,plot=width-left-right,height=50+points.length*42;
  const x=value=>left+(value-low)/range*plot,zero=x(0);
  const svg=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':`${metric} by ${category}`});
  svg.append(svgNode('line',{x1:zero,x2:zero,y1:12,y2:height-15,stroke:'#cad9d5','stroke-width':1}));
  points.forEach((row,index)=>{
    const y=20+index*42,value=values[index],term=binding(row,category),label=term?(term.value===''?'(empty string)':term.value):'[unbound]';
    const text=svgNode('text',{x:left-15,y:y+18,'text-anchor':'end',fill:'#405f65','font-size':12},label.length>29?label.slice(0,26)+'…':label);
    text.append(svgNode('title',{},label));svg.append(text);
    const bar=svgNode('rect',{x:Math.min(zero,x(value)),y,width:Math.max(Math.abs(x(value)-zero),value===0?1:0),height:27,rx:3,fill:index%2?'#537e99':'#257f71'});
    bar.append(svgNode('title',{},`${label}: ${binding(row,metric).value}`));svg.append(bar);
    svg.append(svgNode('text',{x:x(value)+(value<0?-8:8),y:value<0?y-3:y+18,'text-anchor':value<0?'end':'start',fill:'#244f56','font-size':12},binding(row,metric).value));
  });
  $('chart').append(svg);
}
function download(text,type,name) { const url=URL.createObjectURL(new Blob([text],{type})),a=node('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000); }
$('run').addEventListener('click',run);$('cancel').addEventListener('click',()=>active?.abort());
$('query').addEventListener('input',()=>{$('examples').value='';$('example-description').textContent='Custom query. Use SERVICE to query the sources; the coordinator has no local data.';});
$('query').addEventListener('keydown',event=>{if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();run();}});
$('load-example').addEventListener('click',()=>loadExample());$('examples').addEventListener('change',()=>loadExample());$('refresh').addEventListener('click',health);
for(const view of ['table','chart','raw'])$(view+'-tab').addEventListener('click',()=>tab(view));
$('category').addEventListener('change',renderChart);$('metric').addEventListener('change',renderChart);
$('previous').addEventListener('click',()=>{page--;renderTable();});$('next').addEventListener('click',()=>{page++;renderTable();});
$('download').addEventListener('click',()=>{if(result)download(result.raw,result.kind==='graph'?'text/turtle':'application/sparql-results+json',result.kind==='graph'?'federation-result.ttl':'federation-result.json');});
$('csv').addEventListener('click',()=>{if(result?.kind==='select')download(csvResult(result.vars,result.rows),'text/csv;charset=utf-8','federation-result.csv');});
async function init() {
  try {
    const [sources,catalog]=await Promise.all([resource('/api/sources').then(r=>r.json()),resource('/api/examples').then(r=>r.json())]);
    showSources(sources);examples=catalog;$('examples').replaceChildren();
    const custom=node('option','Custom query');custom.value='';$('examples').append(custom);
    for(const example of examples){const item=node('option',example.title);item.value=example.id;$('examples').append(item);}
    $('examples').value=examples.find(item=>item.id==='02')?.id??examples[0].id;
    await loadExample(false);notice('Ready. Choose an example or edit the query, then press Run.');health();
  } catch(error){notice(error.message,'error');}
}
init();

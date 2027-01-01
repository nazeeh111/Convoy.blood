// Exercise the complete offline page with a recording canvas. No network or DOM package.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
const page=fs.readFileSync(new URL('../results/trace/limits/index.html',import.meta.url),'utf8')
assert.match(page,/default-src 'none'/)
assert.doesNotMatch(page,/<(?:img|iframe|link|object|embed)\b|<script[^>]+src=|fetch\(|localStorage|XMLHttpRequest|WebSocket/i)
const raw=JSON.parse(page.match(/id="data">([^<]+)<\/script>/)[1])
const program=page.split('<script>')[1].split('</script>')[0]
const staticIds=[...page.matchAll(/\bid="([A-Za-z0-9_-]+)"/g)].map(x=>x[1])
assert.equal(new Set(staticIds).size,staticIds.length)
function start(doc) {
  const controls={}
  const draw=[]
  const paint={
    fillRect(x,y,w,h){assert.ok([x,y,w,h].every(Number.isFinite));draw.push([this.fillStyle,x,y,w,h])},
    beginPath(){},moveTo(){},lineTo(){},stroke(){},fill(){},
    arc(x,y){assert.ok(x>=0&&x<=1000&&y>=0&&y<=1000);this.point=[x,y]}
  }
  for(const id of staticIds)controls[id]={
    dataset:{}, attributes:{}, height:1000, width:1000,
    addEventListener(name,fn){this[name]=fn},
    setAttribute(k,v){this.attributes[k]=v},
    getContext(name){assert.equal(name,'2d');return paint},
    textContent:id==='data'?JSON.stringify(doc):''
  }
  const state=vm.createContext({
    document:{getElementById(id){assert.ok(controls[id],id);return controls[id]}},
    getComputedStyle:()=>({getPropertyValue:key=>key}),
    matchMedia:()=>({addEventListener(name,fn){assert.equal(name,'change');fn()}})
  })
  vm.runInContext(program,state,{timeout:5000})
  return {controls,draw,paint,state}
}
const {controls:c,draw,paint,state}=start(raw)
assert.equal(c.limit.value,82)
assert.equal(c.verdict.dataset.ok,'false')
assert.match(c.caption.textContent,/552 of 7,225/)
assert.match(c.meaning.textContent,/53 of 168/)
assert.match(c.detail.textContent,/exceeded/)
assert.equal(c.less.attributes['aria-pressed'],'true')
c.enough.click()
assert.equal(c.limit.value,83)
assert.equal(c.verdict.dataset.ok,'true')
assert.match(c.caption.textContent,/3,901 of 7,225/)
assert.match(c.bytes.textContent,/484.4 MiB/)
assert.match(c.detail.textContent,/fits/)
assert.equal(c.enough.attributes['aria-pressed'],'true')
assert.equal(c.less.attributes['aria-pressed'],'false')
c.aligned.click()
assert.equal(c.limit.value,86)
c.less.click()
assert.equal(c.limit.value,82)
let maxCells=0
for(let slots=0;slots<=Number(c.limit.max);slots++) {
  const reachable=raw.grid.filter(v=>v<=slots)
  assert.ok(reachable.length>=maxCells)
  maxCells=reachable.length
  draw.length=0
  c.limit.value=slots
  c.limit.input()
  assert.equal(c.verdict.dataset.ok,String(slots>=83))
  assert.equal(c.caption.textContent,reachable.length.toLocaleString('en-US')+' of 7,225 progress states are reachable.')
  const shaded=new Set()
  for(const [color,x,y,w,h] of draw) {
    if(color!=='--reach')continue
    const row=84-Math.round(y*85/1000)
    for(let j=Math.round(x*85/1000); j<Math.round((x+w)*85/1000); j++) {
      assert.ok(raw.grid[row*85+j]<=slots)
      shaded.add(row*85+j)
    }
  }
  assert.equal(shaded.size,reachable.length)
}
assert.equal(maxCells,raw.grid.length)
let x=0,y=0
const peak=raw.needed.slice()
for(let k=0;k<=raw.steps.length;k++){
  if(k>0) {
    if(raw.steps[k-1].toLowerCase()==='a') x++
    else y++
  }
  c.step.value=k
  c.step.input()
  assert.equal(c.index.textContent,k+' / 168')
  assert.ok(c.detail.textContent.includes(x+' and '+y+'. Peak so far · '+Math.max(0,...peak.slice(0,k))))
  assert.ok(Math.abs(paint.point[0]-(x+.5)*1000/85)<1e-8)
  assert.ok(Math.abs(paint.point[1]-(84.5-y)*1000/85)<1e-8)
}
assert.deepEqual([x,y],[84,84])
assert.ok(c.map.attributes['aria-label'].includes(c.detail.textContent))
assert.equal(vm.runInContext('summary(82).ok',state),false)
const one=start({pair:[2,1],minimum:1,aligned:1,distinct:1,slot_bytes:null,lead:1,max_lead:null,
                 width:2,height:2,steps:'Ab',grid:[0,1,1,1],needed:[1,0]}).controls
assert.ok(one.aligned.hidden)
assert.equal(one.limit.value,0)
one.enough.click()
assert.equal(one.verdict.dataset.ok,'true')
console.log('Checked every shaded state at',Number(c.limit.max)+1,'budgets and all',raw.steps.length+1,'path positions.')

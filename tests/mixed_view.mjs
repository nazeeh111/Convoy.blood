/** Verify the report payload from each raw trial, then exercise the chart's calculations. */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'

const [folder='results/adaptive/first',...files]=process.argv.slice(2)
const page=fs.readFileSync(path.join(folder,'index.html'),'utf8')
assert.ok(page.includes("default-src 'none'"))
assert.ok(!/<(?:link|iframe|img)\b|<script[^>]+src=|\b(?:localStorage|fetch)\s*\(/i.test(page))
const doc=JSON.parse(page.match(/id="records">([^<]+)<\/script>/)[1])
const code=page.split('<script>')[1].split('</script>')[0]
new vm.Script(code)
const policyLabel=vm.runInNewContext(code.slice(code.indexOf("function label("),code.indexOf("function compare("))+";label",Object.create(null))
const start=code.indexOf('function compare('),end=code.indexOf('function el(')
assert.ok(start>0&&end>start)
const {compare,geometry}=vm.runInNewContext(code.slice(start,end)+';({compare,geometry})',Object.create(null))
const inputs=files.length?files:Object.keys(doc).map(n=>path.join(folder,'mixed-'+n+'.json'))
const seen=new Set()
let checks=0,points=0,waves=0
for(const f of inputs){
  const rec=JSON.parse(fs.readFileSync(f,'utf8'))
  const {settings,summary,trials}=rec.comparison
  if(settings.progress_order){
    assert.match(policyLabel("progress-2-0"),/^Progress · /)
    assert.notEqual(policyLabel("progress-2-0"),policyLabel("fixed-2-0"))
    assert.ok(page.includes("fewest revealed rows"))
  }
  const n=settings.lanes
  assert.ok(!seen.has(n))
  seen.add(n)
  const view=doc[n]
  assert.equal(view.memory,rec.cap.memory_max)
  assert.equal(view.swap,rec.cap.swap_off)
  assert.equal(view.slots,settings.slots)
  assert.equal(view.repeats,settings.repeats)
  assert.equal(view.bytes,settings.model_bytes)
  for(const scope of ['engine','http']){
    const set=view[scope], domain=summary.results[scope]
    assert.deepEqual(set.best,domain.best_fixed)
    assert.deepEqual(Object.keys(set.arms).sort(),Object.keys(domain.arms).sort())
    const order=trials.filter(r=>r.scope==='http'&&r.policy==='adaptive').map(r=>r.phases)
    const tasks=[]
    for(let block=0;block<order.length;++block){
      const groups=order[block]
      groups.forEach((p,w)=>p.samples.forEach((item,i)=>{
        const chat=settings.local_chats?.[item.task]??Boolean(item.task%2)
        const reduced=scope==='http'&&settings.cache_method!=='natural'&&w<groups.length/2
        tasks.push([block+1,w+1,i+1,item.task+1,+chat,scope==='engine'?block:block*groups.length+w,+reduced,item.tokens])
      }))
    }
    assert.deepEqual(set.entries,tasks)
    for(const [key,arm] of Object.entries(set.arms)){
      const phases=trials.filter(r=>r.scope===scope&&r.policy===key).flatMap(r=>r.phases)
      const samples=phases.flatMap(p=>p.samples)
      assert.deepEqual(arm.times,samples.map(s=>[s.first_ns,s.elapsed_ns]))
      assert.deepEqual(samples.map(s=>s.task+1),tasks.map(t=>t[3]))
      assert.deepEqual(arm.counters,phases.map(p=>{
        const m=p.metrics
        return [m.process_disk_read_bytes,m.read_batches,m.merged_fetches,m.max_turn_gap,m.turn_gap_limit,
                m.adaptive_span,m.adaptive_wait_calls,m.adaptive_wait_ns,m.fetches,
                ...(settings.ready_groups?[m.layer_turns,m.tight_turns,m.adaptive_ready_groups,m.adaptive_ready_keys]:[])]
      }))
      const durations=samples.map(s=>s.elapsed_ns).sort((a,b)=>a-b)
      assert.equal(arm.p95,durations[Math.ceil(durations.length*.95)-1])
      assert.equal(arm.p99,durations[Math.ceil(durations.length*.99)-1])
      assert.equal(arm.slowest,durations.at(-1))
      const hours=phases.reduce((sum,p)=>sum+p.elapsed_ns,0)/3.6e12
      assert.ok(Math.abs(arm.rate*hours-samples.length)<1e-8)
      assert.equal(arm.peak,Math.max(...phases.map(p=>p.metrics.peak_rss_bytes)))
      const tokens=samples.reduce((sum,p)=>sum+p.tokens,0)
      const device=phases.map(p=>p.metrics.device_read_ops)
      assert.equal(arm.device,device.includes(null)||!tokens?null:device.reduce((a,b)=>a+b,0)/tokens)
      waves+=phases.length
      if(key==='adaptive')continue
      for(const measure of [0,1]){
        const plot=compare(set,key,measure)
        const adaptive=set.arms.adaptive.times.map(t=>t[measure])
        const delta=samples.map((v,i)=>adaptive[i]-(measure?v.elapsed_ns:v.first_ns))
        assert.deepEqual([...plot.delta],delta)
        assert.equal(plot.loss,delta.indexOf(Math.max(...delta)))
        assert.equal(plot.gain,delta.indexOf(Math.min(...delta)))
        assert.equal(plot.slow,adaptive.indexOf(Math.max(...adaptive)))
        assert.equal(plot.faster,delta.filter(d=>d<0).length)
        assert.equal(plot.slower,delta.filter(d=>d>0).length)
        for(const width of [280,640,1120]){
          const g=geometry(plot.delta,width,296)
          for(let i=0;i<delta.length;i++){
            const x=g.x(i),y=g.y(delta[i])
            assert.equal(g.nearest(x),i)
            assert.ok(x>=g.left&&x<=width&&y>=23.99&&y<=272.01)
            assert.equal(Math.sign(g.mid-y),Math.sign(delta[i]))
            points++
          }
        }
        checks+=delta.length
      }
    }
  }
}
assert.equal(seen.size,Object.keys(doc).length)
assert.ok(Number.isFinite(geometry([0,0,0],280,256).y(0)))
console.log(waves,'sets of counters,',checks,'request differences and',points,'chart coordinates checked')

// A host-independent control test. Exercise the source handlers against a
// small DOM double. No claim about layout, fonts or browser support.
class Element {
  constructor(tag){
    this.tag=tag
    this.children=[]
    this.attrs={}
    this.value=''
    this.textContent=''
    this.style={}
    this.dataset={}
    this.clientWidth=760
    this.clientHeight=296
  }
  append(...items){
    if(this.tag==='select'&&!this.children.length)this.value=items[0].value
    this.children.push(...items)
  }
  setAttribute(k,v){this.attrs[k]=String(v)}
  replaceChildren(){this.children=[];this.value=''}
  get options(){return this.children}
  getBoundingClientRect(){return {left:12}}
  focus(){this.focused=true}
}
const ids={}
for (const m of page.matchAll(/<([a-z0-9]+)\b[^>]*\bid="([-a-z]+)"/g)){
  assert.ok(!ids[m[2]],m[2])
  ids[m[2]]=new Element(m[1])
}
for(const name of ['metrics','grid'])ids[name].tBodies=[new Element('tbody')]
ids.records.textContent=JSON.stringify(doc)
ids.scope.value='http'
ids.measure.value='1'
let resize
const context=vm.createContext({
  window:{addEventListener(name,fn){if(name==='resize')resize=fn}},
  document:{getElementById:key=>ids[key],createElement:tag=>new Element(tag),
            createElementNS:(_,tag)=>new Element(tag)}
})
vm.runInContext(code,context)
const choose=(key,value)=>{ids[key].value=String(value);ids[key].onchange()}
const verifyPoint=(view,fixed,index,metric)=>{
  const [block,wave,pos,task,,phase]=view.entries[index]
  assert.equal(ids.position.textContent,'Block '+block+' · Wave '+wave+' · Position '+pos)
  assert.ok(ids['pair-title'].textContent.startsWith('Task '+task+' · '))
  assert.equal(ids.ordinal.textContent,(index+1)+' / '+view.entries.length)
  const a=view.arms.adaptive.times[index], b=view.arms[fixed].times[index]
  const diff=a[metric]-b[metric]
  assert.equal(ids.change.className,diff>0?'loss':diff<0?'gain':'')
  const rows=ids.metrics.tBodies[0].children
  const display=v=>(v/1e6).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})
  for(let j=0;j<2;j++){
    assert.equal(rows[j].children[1].textContent,display(a[j]))
    assert.equal(rows[j].children[2].textContent,display(b[j]))
  }
  assert.equal(rows[4].children[1].textContent,view.arms.adaptive.counters[phase][8].toLocaleString('en-US'))
  assert.equal(rows[5].children[2].textContent,view.arms[fixed].counters[phase][1].toLocaleString('en-US'))
}
for(const [n,profile] of Object.entries(doc)){
  choose('lanes',n)
  for(const scope of ['http','engine']){
    choose('scope',scope)
    const view=profile[scope]
    assert.equal(ids.grid.tBodies[0].children.length,Object.keys(view.arms).length)
    for(const key of Object.keys(view.best)){
      choose('baseline',key)
      const name=view.best[key]
      for(const column of [0,1]){
        choose('measure',column)
        const values=compare(view,name,column)
        for(const action of ['slow','loss','gain']){
          if(ids[action].disabled)continue
          ids[action].onclick()
          verifyPoint(view,name,values[action],column)
        }
        ids.pair.value='2'
        ids.pair.oninput()
        verifyPoint(view,name,1,column)
        for(const w of [288,1192]){
          ids.chart.clientWidth=w
          resize()
          const g=geometry(values.delta,w,ids.chart.clientHeight)
          ids.chart.onclick({clientX:g.x(2)+12})
          verifyPoint(view,name,2,column)
        }
      }
    }
    if(view.arms['stall-only']){
      choose('baseline','stall-only')
      assert.equal(ids.versus.textContent,'Feedback')
      assert.match(ids.basis.textContent,/against Feedback only$/)
      const selected=Number(ids.pair.value)-1
      const phase=view.entries[selected][5]
      const counts=view.arms.adaptive.counters[phase]
      const lines=ids.metrics.tBodies[0].children
      for(let j=0;j<3;j++)assert.equal(lines[8+j].children[1].textContent,counts[9+j].toLocaleString('en-US'))
      assert.equal(lines[10].children[2].textContent,'0')
      assert.ok(!Object.values(view.best).includes('stall-only'))
    }
    const wanted=ids.ordinal.textContent
    ids.grid.tBodies[0].children[1].children[0].children[0].onclick()
    assert.equal(ids.ordinal.textContent,wanted)
    assert.equal(ids.pair.focused,true)
    choose('measure',0)
    assert.equal(ids.ordinal.textContent,wanted)
    choose('scope',scope==='http'?'engine':'http')
    assert.equal(ids.ordinal.textContent,wanted)
  }
}
console.log('Selectors, jumps, keyboard-accessible range input and chart picking passed with a DOM double')

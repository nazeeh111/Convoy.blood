/** Unit-test the numeric functions in the local report without a browser. */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import path from 'node:path'

const file = process.argv[2] || 'results/explore.html'
const page = fs.readFileSync(file, 'utf8')
const data = JSON.parse(page.match(/id="records">([^<]+)<\/script>/)[1])
const source = page.split('<script>')[1].split('</script>')[0]
new vm.Script(source)
const functions = ['compare', 'scale'].map(name => {
  const start = source.indexOf('function ' + name + '(')
  assert.ok(start >= 0)
  return source.slice(start, source.indexOf('\n}', start) + 2)
})
const {compare,scale} = vm.runInNewContext(functions.join('\n') + '\n;({compare,scale})', Object.create(null))
let cells = 0
for (const [key,record] of Object.entries(data)) {
  const language = ['language','language-single'].includes(key)
  assert.equal(record.language,language)
  if (record.history || language) {
    assert.ok(['swatch','grouped','neon','language','language-single'].includes(key))
    const kernel = key === 'neon'
    const folder = language ? process.argv[3] : kernel ? 'results/runtime' : 'results/swatch/performance'
    const files = kernel ? [1,2,3,4].map(i=>'block'+i+'.jsonl') : ['trials.jsonl']
    const runs = files.flatMap(file=>fs.readFileSync(path.join(folder,file),'utf8').trim().split('\n').map(l=>JSON.parse(l)))
    const candidate = language ? (key==='language'?'grouped':'single') :
      kernel ? 'grouped-neon' : key === 'grouped' ? 'span4' : 'convoy'
    for (const scope of ['engine','server']) {
      for (const control of Object.keys(record[scope]).filter(c=>c!=='convoy')) {
        const raw = language ? control : kernel ?
          ({ggml:'grouped',interleaved:'interleaved-neon',single:'single-neon'}[control] || control) :
          control === 'single' ? 'convoy' : control
        for (const rate of [true,false]) {
          const {points,metric}=compare(record[scope],control,rate)
          const axis=scale(points)
          assert.equal(points.length,16)
          for (const [i,{a,b,value,lo,hi}] of points.entries()) {
            const rows = arm=>runs.filter(r=>r.scope===scope && r.arm===arm && r.agents===i+1)
            const left=rows(candidate), right=rows(raw)
            const reduced=(values,drop)=>{
              const keep=values.filter(r=>r.repeat!==drop)
              const t=keep.flatMap(r=>r.samples.map(s=>kernel||language?s.at(-1):s.elapsed_ns)).sort((a,b)=>a-b)
              const success=language?keep.reduce((s,r)=>s+r.matches,0):t.length
              return rate ? 3.6e12*success/keep.reduce((s,r)=>s+r.stats.elapsed_ns,0) :
                     t[Math.ceil(.95*t.length)-1]/1e6
            }
            const delta=(k)=>(reduced(left,k)/reduced(right,k)-1)*(rate?1:-1)
            const variations=[0,1,2,3].map(delta)
            assert.ok(Math.abs(value-delta(-1))<1e-10)
            assert.ok(Math.abs(lo-Math.min(...variations))<1e-10)
            assert.ok(Math.abs(hi-Math.max(...variations))<1e-10)
            const count=r=>language?r.matches:r.samples.length
            assert.equal(b.wins,left.filter((r,k)=>r.stats.elapsed_ns*count(right[k])<right[k].stats.elapsed_ns*count(r)).length)
            assert.ok(a[metric]>0 && b[metric]>0)
            for (const v of [lo,hi,value]) assert.ok(axis.low*axis.step<=v+1e-9 && v<=axis.high*axis.step+1e-9)
            cells++
          }
        }
      }
    }
    continue
  }
  assert.ok(['guarded', 'q4', 'chat'].includes(key))
  const rows = fs.readFileSync(path.join('results', key, 'sensitivity.csv'), 'utf8').trim().split(/\r?\n/)
  const fields = rows.shift().split(',')
  assert.equal(rows.length, 80)
  for (const row of rows) {
    const values = row.split(',')
    const ref = Object.fromEntries(fields.map((k,i)=>[k,values[i]]))
    for (const rate of [true, false]) {
      const {points,metric} = compare(record[ref.scope], ref.control, rate)
      const axis = scale(points)
      assert.ok(axis.step > 0 && axis.low <= 0 && axis.high >= 0 && axis.high > axis.low)
      assert.ok(axis.high - axis.low <= 7)
      assert.equal(points.length, 16)
      const {a,b,lo,hi,value} = points[Number(ref.agents)-1]
      assert.equal(metric,rate?'tasks_per_hour':'p95_ms')
      assert.ok(a[metric] > 0 && b[metric] > 0)
      assert.equal(b.wins,Number(ref.faster_pairs))
      const main = rate ? Number(ref.task_rate_change) : -Number(ref.p95_change)
      assert.ok(Math.abs(value-main)<1e-10)
      const low = rate ? Number(ref.min_rate_change_without_one) : -Number(ref.max_p95_change_without_one)
      const high = rate ? Number(ref.max_rate_change_without_one) : -Number(ref.min_p95_change_without_one)
      assert.equal(lo,low)
      assert.equal(hi,high)
      assert.ok(lo<=hi)
      for (const v of [lo,hi,value]) assert.ok(axis.low*axis.step<=v+1e-9 && v<=axis.high*axis.step+1e-9)
      cells++
    }
  }
}
assert.equal(cells,process.argv[3]?1536:1152)
console.log(cells,'plotted changes, signs, sensitivity ranges and axis extents checked')

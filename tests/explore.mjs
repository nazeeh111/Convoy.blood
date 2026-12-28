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
assert.equal(cells,Object.keys(data).length*160)
console.log(cells,'plotted changes, signs, sensitivity ranges and axis extents checked')

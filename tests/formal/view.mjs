export const title = "When can a ready row still wait?"
export function state(v) {
  const ready = Object.keys(v.age).filter(i => Number(v.age[i]) >= 0)
  if (!ready.length) return "No parked work"
  if (!v.slow) return "Dispatch without grace"
  if (ready.length === Object.keys(v.age).length || ready.some(i => !Number(v.credit[i]))) {
    return "Must dispatch"
  }
  return "Grace still available"
}
export function step(name) {
  return ({Arrive:"A row becomes ready", Cancel:"A client leaves", Grace:"Spend one tick",
           Turn:"Serve at least the owner"})[name] ?? "Dispatch"
}

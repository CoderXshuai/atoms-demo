按完整日期筛选，先排序后绘图，空数据保留标题和提示。刻度外提供读屏可访问的数字，不靠颜色传递涨跌。

```tsx
type Point = { day: string; value: number }
function Trend({rows,from,to}:{rows:Point[];from:string;to:string}){
  const shown = rows.filter(r=>r.day>=from&&r.day<=to).sort((a,b)=>a.day.localeCompare(b.day))
  if (!shown.length) return <p role="status">所选日期暂无记录</p>
  const top=Math.max(1,...shown.map(p=>Math.abs(p.value)))
  return <section><h2>合计 {shown.reduce((a,p)=>a+p.value,0)}</h2>
    <ol>{shown.map(p=><li key={p.day}>{p.day} <meter min={-top} max={top} value={p.value}/>{p.value}</li>)}</ol></section>
}
```

标题直接表达产品能带来的具体结果。主行动指向可用的表单或功能，次行动指向详情。根据业务替换示例文本。移动端按阅读顺序堆叠。

```tsx
function Intro({onStart}:{onStart:()=>void}){
 return <main><header><h1>把本周订单汇成一张备货单</h1>
 <button onClick={onStart}>上传订单</button><a href="#details">查看支持的格式</a></header>
 <section id="details"><h2>支持哪些订单？</h2><p>每行包含商品编号和数量的 CSV 文件。</p></section></main>
}
```

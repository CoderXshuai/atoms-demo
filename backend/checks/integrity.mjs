// A final Engineer check on a throwaway build, before any QA suite is sealed.
// Only broken native navigation, missing resources and persistent viewport faults block.
export async function inspectEntrances(page) {
  const defects = new Set()
  const uncertain = new Set()
  const counts = { widths: [], links: 0, images: 0, probes: 0 }
  const settle = async () => {
    await page.waitForFunction(
      () =>
        document.querySelector('#root')?.childElementCount ||
        document.querySelector('#root')?.innerText.trim(),
      null,
      { timeout: 3000 },
    )
    await page.evaluate(
      () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
    )
    await page.waitForLoadState('networkidle', { timeout: 900 }).catch(() => {})
  }
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 830 })
    await settle()
    const scan = await page.evaluate(async () => {
      const shown = (el) =>
        el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) &&
        el.getClientRects().length > 0
      const root = document.querySelector('#root')
      const visibleContent =
        [...root.querySelectorAll('h1,h2,h3,p,section,main,button,input,svg,img,canvas,video')].some(
          shown,
        ) ||
        (shown(root) && root.innerText.trim().length > 0)
      const images = [...root.querySelectorAll('img')].filter(shown).slice(0, 60)
      await Promise.race([
        Promise.allSettled(images.map((img) => img.decode())),
        new Promise((resolve) => setTimeout(resolve, 650)),
      ])
      const broken = images
        .filter((img) => img.complete && !img.naturalWidth)
        .map((img) => (img.alt || img.dataset.test || 'img').slice(0, 40))
      const suspects = []
      let links = 0
      for (const [i, el] of [...root.querySelectorAll('a,nav button,[role=navigation] button')].entries()) {
        if (!shown(el) || el.matches('[disabled],[aria-disabled=true],[download]')) continue
        const label = (el.innerText || el.ariaLabel || el.dataset.test || el.localName).trim().slice(0, 45)
        if (el.localName === 'button') {
          if (!el.form && !el.matches('[aria-current],[aria-selected=true]'))
            suspects.push({ i, label, button: true })
          continue
        }
        if (!el.hasAttribute('href') && !el.matches('[role=link],[role=button]')) continue
        links++
        const raw = (el.getAttribute('href') || '').trim()
        if (/^(mailto:|tel:|https?:\/\/|\/\/)/i.test(raw)) continue
        if (raw === '/' || raw === './') continue
        let id = raw.split('#')[1] || ''
        try {
          id = decodeURIComponent(id)
        } catch {
          /* inspect the original string */
        }
        if (
          /^(\/|\.\/)?#/.test(raw) &&
          id &&
          (document.getElementById(id) || document.getElementsByName(id).length)
        )
          continue
        suspects.push({ i, label, href: raw.slice(0, 70) })
      }
      return {
        blank: !visibleContent,
        broken,
        images: images.length,
        links,
        overflow: document.documentElement.scrollWidth - innerWidth,
        suspects: suspects.sort((a, b) => Number(!!a.button) - Number(!!b.button)).slice(0, 12),
      }
    })
    counts.widths.push(width)
    counts.images += scan.images
    counts.links += scan.links
    if (scan.blank) defects.add(width + 'px 页面没有可见内容')
    if (scan.broken.length) defects.add(width + 'px 无法加载图片 ' + scan.broken.slice(0, 3).join(', '))
    if (scan.overflow > 8) {
      await page.waitForTimeout(220)
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
      if (overflow > 8) defects.add(width + 'px 页面横向溢出 ' + overflow + 'px，请在容器内部滚动或重排')
    }
    // Reuse the smoke browser. Intercept a native default only after application
    // handlers have run. A JS-controlled anchor can be legitimate without an id.
    for (const [index, item] of scan.suspects.entries()) {
      if (index >= 3) {
        uncertain.add(item.label)
        continue
      }
      const result = await page.evaluate(async ({ i, label }) => {
        const root = document.getElementById('root')
        const el = root.querySelectorAll('a,nav button,[role=navigation] button')[i]
        if (
          !el ||
          (el.innerText || el.ariaLabel || el.dataset.test || el.localName).trim().slice(0, 45) !== label
        )
          return { skipped: true }
        let native = false
        const intercept = (e) => {
          native = !e.defaultPrevented
          e.preventDefault()
        }
        const state = () => root.innerHTML.slice(0, 120000) + scrollY
        const before = state()
        window.addEventListener('click', intercept)
        try {
          el.click()
        } finally {
          window.removeEventListener('click', intercept)
        }
        const hash = el.getAttribute('href')
        if (native && hash?.startsWith('#') && hash.length > 1) location.hash = hash
        await new Promise((resolve) => setTimeout(resolve, 180))
        return { native, changed: state() !== before, reset: !!location.hash }
      }, item)
      if (result.skipped) {
        uncertain.add(item.label)
        continue
      }
      counts.probes++
      if (!result.changed && result.native && !item.button)
        defects.add(
          width +
            'px 无效导航「' +
            item.label +
            '」→ ' +
            (item.href || '空链接') +
            '，请绑定真实目标或实现交互',
        )
      else if (!result.changed) uncertain.add(item.label)
      if (result.changed || result.reset) {
        await page.goto('http://127.0.0.1:8080/')
        await page.reload()
        await settle()
      }
    }
  }
  return { ...counts, defects: [...defects].slice(0, 8), review: [...uncertain].slice(0, 8) }
}

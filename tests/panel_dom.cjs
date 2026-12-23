// A small DOM for the VM probes. Serialize only on read so a string supplied
// as a child can never produce an element or an attribute in the assertions.
function escapeText(value) {
  return String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
}

function makeElement(tag, namespaceURI) {
  const attrs = new Map()
  const classes = new Set()
  const listeners = new Map()
  let children = []
  const node = {
    tag, namespaceURI, dataset: {}, style: {}, hidden: false, open: false, value: '',
    selectedRange: null, focused: false, selected: false,
    selectionStart: 0, selectionEnd: 0,
    classList: {
      add: (name) => classes.add(name),
      remove: (name) => classes.delete(name),
      contains: (name) => classes.has(name),
      toggle(name, on = !classes.has(name)) { if (on) classes.add(name); else classes.delete(name) },
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, [])
      listeners.get(type).push(fn)
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type)
      if (!list) return
      const idx = list.indexOf(fn)
      if (idx >= 0) list.splice(idx, 1)
    },
    dispatchEvent(evt) {
      for (const fn of [...(listeners.get(evt?.type) || [])]) fn(evt)
    },
    focus() {
      node.focused = true
      document.activeElement = node
    },
    select() {
      node.selected = true
      node.selectionStart = 0
      node.selectionEnd = String(node.value || '').length
    },
    setSelectionRange(start, end) {
      node.selectedRange = [start, end]
      node.selectionStart = start
      node.selectionEnd = end
    },
    appendChild(child) { children.push(child); return child },
    removeChild(child) {
      const idx = children.indexOf(child)
      if (idx >= 0) children.splice(idx, 1)
      return child
    },
    get children() { return children },
    querySelectorAll: () => [],
    closest: () => null,
    setAttribute(key, value) { attrs.set(key, String(value)) },
    getAttribute(key) { return attrs.get(key) ?? null },
    replaceChildren(...nodes) { children = nodes },
    set textContent(value) { children = [String(value)] },
    get textContent() { return children.map((child) => child.textContent ?? String(child)).join('') },
    get innerHTML() { return children.map((child) => child.outerHTML ?? escapeText(child)).join('') },
    get outerHTML() {
      const attributes = [...attrs].map(([k, v]) => ` ${k}="${escapeText(v).replaceAll('"', '&quot;')}"`).join('')
      return `<${tag}${attributes}>${this.innerHTML}</${tag}>`
    },
  }
  return node
}

const docListeners = new Map()
document.addEventListener = (type, fn) => {
  if (!docListeners.has(type)) docListeners.set(type, [])
  docListeners.get(type).push(fn)
}
document.removeEventListener = (type, fn) => {
  const list = docListeners.get(type)
  if (!list) return
  const idx = list.indexOf(fn)
  if (idx >= 0) list.splice(idx, 1)
}
document.dispatchEvent = (evt) => {
  for (const fn of [...(docListeners.get(evt?.type) || [])]) fn(evt)
}
if (!('activeElement' in document)) document.activeElement = null
document.createElement = (tag) => makeElement(tag, 'http://www.w3.org/1999/xhtml')
document.createElementNS = (ns, tag) => makeElement(tag, ns)
if (!document.body) document.body = makeElement('body', 'http://www.w3.org/1999/xhtml')
if (globalThis.els) document.getElementById = (id) => (globalThis.els[id] ??= document.createElement('div'))

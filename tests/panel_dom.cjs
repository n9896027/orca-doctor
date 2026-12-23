// A small DOM for the VM probes. Serialize only on read so a string supplied
// as a child can never produce an element or an attribute in the assertions.
function escapeText(value) {
  return String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
}

function makeElement(tag, namespaceURI) {
  const attrs = new Map()
  const classes = new Set()
  let children = []
  return {
    tag, namespaceURI, dataset: {}, style: {}, hidden: false, open: false,
    classList: {
      add: (name) => classes.add(name),
      remove: (name) => classes.delete(name),
      contains: (name) => classes.has(name),
      toggle(name, on = !classes.has(name)) { if (on) classes.add(name); else classes.delete(name) },
    },
    addEventListener() {},
    removeEventListener() {},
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
}

document.createElement = (tag) => makeElement(tag, 'http://www.w3.org/1999/xhtml')
document.createElementNS = (ns, tag) => makeElement(tag, ns)
if (globalThis.els) document.getElementById = (id) => (globalThis.els[id] ??= document.createElement('div'))

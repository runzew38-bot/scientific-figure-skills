// Evaluate in an open renderer SVG. Distances and bounding rectangles are in panel-local mm.
async () => {
    const root = document.documentElement;
    const pending = reason => ({status: "requires_measurement", reason});
    if (root.namespaceURI !== "http://www.w3.org/2000/svg" || root.localName !== "svg" || !document.fonts) {
        return {...pending("A standalone SVG and a browser font engine are required."), items: []};
    }
    await document.fonts.ready;
    const items = Array.from(root.querySelectorAll("text"), (text, index) => {
        const panel = text.closest("g[data-panel]");
        const key = {panel: panel?.dataset.panel ?? null, node: text.dataset.node ?? null, index};
        if (!panel) return {...key, ...pending("Missing panel viewport.")};
        const clip = root.ownerDocument.getElementById("clip." + key.panel);
        const rect = clip?.firstElementChild;
        const owner = panel.hasAttribute("clip-path") ? panel : panel.parentElement;
        if (!rect || rect.localName !== "rect" || owner.getAttribute("clip-path") !== "url(#" + clip.id + ")") {
            return {...key, ...pending("Expected the renderer's rectangular panel clip.")};
        }
        const style = getComputedStyle(text);
        const font = {family: style.fontFamily, size: style.fontSize};
        if (style.stroke !== "none" && parseFloat(style.strokeWidth) > 0) {
            return {...key, font, ...pending("Painted stroke bounds require an ink measurement.")};
        }
        try {
            const b = text.getBBox(); // Unclipped, laid out with the fonts used by this browser.
            const panelMatrix = panel.getScreenCTM(), textMatrix = text.getScreenCTM();
            if (!panelMatrix || !textMatrix) return {...key, font, ...pending("Unavailable viewport transform.")};
            const local = panelMatrix.inverse().multiply(textMatrix);
            const corners = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height],
                             [b.x + b.width, b.y + b.height]].map(([x, y]) =>
                                 new DOMPoint(x, y).matrixTransform(local));
            const xs = corners.map(p => p.x), ys = corners.map(p => p.y);
            const bounds = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
            let [x, y, w, h] = ["x", "y", "width", "height"].map(k => rect[k].baseVal.value);
            if (owner !== panel) {
                const toPanel = panelMatrix.inverse().multiply(owner.getScreenCTM());
                const origin = new DOMPoint(x,y).matrixTransform(toPanel);
                x = origin.x; y = origin.y; w *= toPanel.a; h *= toPanel.d;
            }
            if (!(b.width > 0 && b.height > 0 && w > 0 && h > 0) || !bounds.every(Number.isFinite)) {
                return {...key, font, ...pending("The browser did not return a usable text or viewport box.")};
            }
            const inside = bounds[0] >= x && bounds[1] >= y && bounds[2] <= x + w && bounds[3] <= y + h;
            return {...key, font, bounds, viewport: [x, y, x + w, y + h], status: inside ? "inside" : "overflow"};
        } catch (error) {
            return {...key, font, ...pending(String(error))};
        }
    });
    let status = "not_applicable";
    if (items.length) status = "inside";
    if (items.some(i => i.status === "requires_measurement")) status = "requires_measurement";
    if (items.some(i => i.status === "overflow")) status = "overflow";
    return {figure: root.id, revision: root.dataset.revision, status, items};
}

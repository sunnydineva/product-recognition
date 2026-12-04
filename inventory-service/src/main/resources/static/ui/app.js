import {request, adjustmentBody, createAdjustments} from "./core.js";

const el = id => document.getElementById(id);
let productPage = 0, historyPage = 0, query = "", selected = null;
let productVersion = 0, historyVersion = 0, selectionVersion = 0;
let stockRefreshVersion = 0;
let adjustments;
let sending = false;
let searchTimer;
const nameDrafts = new Map(), nameSaves = new Set();
const nameResults = new Map();

function productStatus(id) {
    const result = nameResults.get(id);
    status("productStatus", result?.message ?? "", result?.kind ?? "");
}

function lockProduct() {
    el("productFields").disabled = !selected || nameSaves.has(selected.id);
}

async function refreshStock(id, version) {
    const refreshVersion = ++stockRefreshVersion;
    let product;
    try {
        product = await request(`/products/${id}`);
    } catch (error) {
        if (refreshVersion !== stockRefreshVersion ||
            version !== selectionVersion || selected?.id !== id) return;
        throw error;
    }
    if (refreshVersion !== stockRefreshVersion ||
        version !== selectionVersion || selected?.id !== id) return;
    selected.stock = product.stock;
    el("selectedStock").textContent = `Наличност: ${product.stock.quantity}`;
    await loadHistory();
}

function status(id, message, kind = "") {
    el(id).textContent = message;
    el(id).className = kind;
}
function row(body, values) {
    const tr = document.createElement("tr");
    for (const value of values) {
        const td = document.createElement("td");
        td.textContent = value ?? "—";
        tr.appendChild(td);
    }
    body.appendChild(tr);
    return tr;
}
function pagination(prefix, page) {
    el(prefix + "Prev").disabled = page.first;
    el(prefix + "Next").disabled = page.last;
    el(prefix + "Page").textContent = page.totalPages
        ? `${page.number + 1} / ${page.totalPages}` : "0 / 0";
}
function lockAdjustment() {
    el("adjustFields").disabled = !adjustments || !!adjustments.pending || sending;
    el("retry").hidden = !adjustments?.pending;
    el("retry").disabled = sending;
    el("pendingHelp").hidden = !adjustments?.pending;
}

async function loadProducts() {
    clearTimeout(searchTimer);
    const version = ++productVersion;
    status("productsStatus", "Зареждане…");
    el("products").replaceChildren();
    el("productsPrev").disabled = el("productsNext").disabled = true;
    try {
        const params = new URLSearchParams({page: productPage, size: 20, sort: "createdAt,desc"});
        params.append("sort", "id,desc");
        if (query) params.set("search", query);
        const page = await request(`/products?${params}`);
        if (version !== productVersion) return;
        for (const product of page.content) {
            const tr = row(el("products"), [product.sku, product.name, product.note,
                product.stock.quantity, product.active ? "Да" : "Не"]);
            const imageCell = document.createElement("td");
            if (product.imageUrl) {
                const thumb = document.createElement("img");
                thumb.className = "product-thumb";
                thumb.src = product.imageUrl;
                thumb.alt = `Изображение ${product.name}`;
                const enlarge = document.createElement("button");
                enlarge.type = "button";
                enlarge.className = "thumb-button";
                enlarge.setAttribute("aria-label", `Увеличи изображението ${product.name}`);
                enlarge.onclick = () => showLargeImage(product.imageUrl, product.name);
                thumb.onerror = () => { const missing = document.createElement("span"); missing.className = "missing-thumb"; missing.textContent = "Няма"; enlarge.replaceWith(missing); };
                enlarge.appendChild(thumb);
                imageCell.appendChild(enlarge);
            } else {
                const missing = document.createElement("span");
                missing.className = "missing-thumb";
                missing.textContent = "Няма";
                imageCell.appendChild(missing);
            }
            tr.insertBefore(imageCell, tr.firstChild);
            const td = document.createElement("td");
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = "Редактирай";
            button.setAttribute("aria-label", `Редактирай ${product.sku}`);
            button.onclick = () => selectProduct(product.id);
            td.appendChild(button);
            tr.appendChild(td);
        }
        pagination("products", page);
        status("productsStatus", page.content.length
            ? `Общо: ${page.totalElements}. Обновено: ${new Date().toLocaleTimeString("bg-BG")}`
            : "Няма продукти за показване.");
    } catch (error) {
        if (version === productVersion) status("productsStatus", `Неуспешно зареждане: ${error.message}`, "error");
    }
}

async function selectProduct(id, focus = true) {
    const version = ++selectionVersion;
    const nameResult = nameResults.get(id);
    selected = null;
    lockProduct();
    ++historyVersion;
    el("detail").hidden = el("historySection").hidden = true;
    try {
        const product = await request(`/products/${id}`);
        if (version !== selectionVersion) return;
        // A GET started before a successful PATCH may still contain the old name.
        const latestResult = nameResults.get(id);
        if (latestResult !== nameResult && latestResult?.name !== undefined) {
            product.name = latestResult.name;
        }
        selected = product;
        historyPage = 0;
        el("detail").hidden = el("historySection").hidden = false;
        el("selectedHeading").textContent = `${product.sku} — ${product.name}`;
        setSelectedImage(product);
        el("selectedStock").textContent = `Наличност: ${product.stock.quantity}`;
        el("productName").value = nameDrafts.get(id) ?? product.name;
        productStatus(id);
        lockProduct();
        el("quantity").value = "";
        el("note").value = "";
        lockAdjustment();
        if (focus) el("selectedHeading").focus();
        await loadHistory();
    } catch (error) {
        if (version === selectionVersion) status("productsStatus", `Неуспешен избор: ${error.message}`, "error");
    }
}

function setSelectedImage(product) {
    const image = el("selectedImage");
    const placeholder = el("imagePlaceholder");
    image.onerror = () => { image.hidden = true; placeholder.hidden = false; el("enlargeImage").disabled = true; };
    if (product.imageUrl) {
        image.src = product.imageUrl;
        image.alt = `Изображение ${product.name}`;
        image.hidden = false;
        placeholder.hidden = true;
        el("enlargeImage").disabled = false;
    } else {
        image.removeAttribute("src");
        image.hidden = true;
        placeholder.hidden = false;
        el("enlargeImage").disabled = true;
    }
}
function showLargeImage(url, alt) {
    el("largeImage").src = url;
    el("largeImage").alt = `Увеличено изображение ${alt}`;
    el("imageDialog").showModal();
}
async function waitForImageUpdate(id, oldVersion, selectedAtRequest) {
    for (let attempt = 0; attempt < 12; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 3000));
        if (selected?.id !== id || selectionVersion !== selectedAtRequest) return;
        try {
            const latest = await request(`/products/${id}`);
            if (latest.imageVersion && latest.imageVersion !== oldVersion) {
                selected = {...selected, imageUrl: latest.imageUrl, imageVersion: latest.imageVersion};
                setSelectedImage(selected);
                loadProducts();
                status("imageStatus", "Основното изображение е обновено.", "success");
                return;
            }
        } catch { /* Retry through the bounded polling window. */ }
    }
    if (selected?.id === id && selectionVersion === selectedAtRequest) {
        status("imageStatus", "Изображението още се обработва. Обновете страницата след малко.", "error");
    }
}

async function loadHistory() {
    if (!selected) return;
    const version = ++historyVersion;
    status("historyStatus", "Зареждане…");
    el("history").replaceChildren();
    el("historyPrev").disabled = el("historyNext").disabled = true;
    try {
        const params = new URLSearchParams({page: historyPage, size: 20});
        params.append("sort", "createdAt,desc");
        params.append("sort", "id,desc");
        const page = await request(`/products/${selected.id}/stock-movements?${params}`);
        if (version !== historyVersion) return;
        for (const movement of page.content) {
            row(el("history"), [movement.id, new Date(movement.createdAt).toLocaleString("bg-BG"),
                movement.quantityDelta > 0 ? `+${movement.quantityDelta}` : movement.quantityDelta,
                movement.quantityAfter, movement.source, movement.note]);
        }
        pagination("history", page);
        status("historyStatus", page.content.length ? `Движения: ${page.totalElements}` : "Няма записани движения.");
    } catch (error) {
        if (version === historyVersion) status("historyStatus", `Неуспешно зареждане: ${error.message}`, "error");
    }
}

async function sendAdjustment() {
    if (sending || !adjustments?.pending) return;
    const productId = adjustments.pending.productId;
    sending = true;
    lockAdjustment();
    status("adjustStatus", `Изпраща се ръчна корекция за inventory ID ${productId}…`);
    try {
        const movement = await adjustments.send();
        const successMessage = `Приложено в inventory. Продукт ID ${productId}, движение #${movement.id}, наличност след движението: ${movement.quantityAfter}.`;
        status("adjustStatus", successMessage, "success");
        await loadProducts();
        if (selected?.id === productId) {
            try {
                await refreshStock(productId, selectionVersion);
            } catch (error) {
                status("productsStatus",
                    `Неуспешно обновяване на наличността: ${error.message}`, "error");
            }
        }
    } catch (error) {
        const unknown = adjustments.pending;
        status("adjustStatus", unknown
            ? `Непотвърден резултат за продукт ID ${productId}: ${error.message}. Повторете същата заявка, не създавайте нова.`
            : `Корекцията е отхвърлена (${error.message}). Проверете продукта, количеството и наличността.`, "error");
    } finally {
        sending = false;
        lockAdjustment();
    }
}

function searchInput() {
    clearTimeout(searchTimer);
    ++productVersion; // Invalidate even before the debounced request starts.
    query = el("search").value.trim();
    productPage = 0;
    el("products").replaceChildren();
    el("productsPrev").disabled = el("productsNext").disabled = true;
    status("productsStatus", "Зареждане…");
}
el("search").oninput = () => {
    searchInput();
    searchTimer = setTimeout(loadProducts, 350);
};
el("searchForm").onsubmit = event => {
    event.preventDefault();
    searchInput();
    loadProducts();
};
el("refresh").onclick = () => {
    loadProducts();
    if (selected) {
        const version = selectionVersion;
        refreshStock(selected.id, version).catch(error => {
            if (version === selectionVersion) status("productsStatus", `Неуспешно зареждане: ${error.message}`, "error");
        });
    }
};
el("productName").oninput = () => {
    if (selected) nameDrafts.set(selected.id, el("productName").value);
};
el("productForm").onsubmit = async event => {
    event.preventDefault();
    if (!selected || nameSaves.has(selected.id)) return;
    const id = selected.id;
    const draft = el("productName").value, name = draft.trim();
    nameDrafts.set(id, draft);
    if (!name || name.length > 255) {
        status("productStatus", "Въведете име до 255 символа.", "error");
        return;
    }
    nameSaves.add(id);
    nameResults.set(id, {message: "Запазване…"});
    lockProduct();
    productStatus(id);
    try {
        const product = await request(`/products/${id}`, {
            method: "PATCH",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({name}),
        });
        nameResults.set(id, {name: product.name, message: "Името е запазено.", kind: "success"});
        if (nameDrafts.get(id) === draft) nameDrafts.delete(id);
        if (selected?.id === id) {
            selected.name = product.name;
            el("selectedHeading").textContent = `${selected.sku} — ${product.name}`;
            el("productName").value = nameDrafts.get(id) ?? product.name;
            productStatus(id);
        }
        loadProducts();
    } catch (error) {
        nameResults.set(id, {message: `Неуспешно запазване: ${error.message}`, kind: "error"});
        if (selected?.id === id) productStatus(id);
    } finally {
        nameSaves.delete(id);
        lockProduct();
    }
};
for (const [id, delta] of [["productsPrev", -1], ["productsNext", 1]]) {
    el(id).onclick = () => { productPage = Math.max(0, productPage + delta); loadProducts(); };
}
for (const [id, delta] of [["historyPrev", -1], ["historyNext", 1]]) {
    el(id).onclick = () => { historyPage = Math.max(0, historyPage + delta); loadHistory(); };
}
el("adjustForm").onsubmit = event => {
    event.preventDefault();
    if (!selected || !adjustments || adjustments.pending || sending) return;
    try {
        const body = adjustmentBody(el("operation").value, el("quantity").value, el("note").value);
        const verb = body.operation === "INCREASE" ? "Добавяне" : "Изваждане";
        if (!confirm(`${verb} на ${body.quantity} бр. за ${selected.sku} — ${selected.name}?\nТова променя реалната наличност.`)) return;
        adjustments.begin(selected.id, body);
        sendAdjustment();
    } catch (error) {
        status("adjustStatus", error.message, "error");
    }
};
el("retry").onclick = sendAdjustment;
el("enlargeImage").onclick = () => selected?.imageUrl && showLargeImage(selected.imageUrl, selected.name);
el("closeImageDialog").onclick = () => el("imageDialog").close();
el("imageDialog").onclick = event => { if (event.target === el("imageDialog")) el("imageDialog").close(); };
el("replaceImageForm").onsubmit = async event => {
    event.preventDefault();
    if (!selected) return;
    const file = el("replaceImage").files[0];
    if (!file) return status("imageStatus", "Изберете изображение.", "error");
    const form = new FormData();
    form.append("image", file);
    const id = selected.id, oldVersion = selected.imageVersion, selectedAtRequest = selectionVersion;
    el("replaceImageButton").disabled = true;
    status("imageStatus", "Изпращане на самостоятелна замяна…");
    try {
        const response = await fetch(`/api/yolo/products/${encodeURIComponent(selected.sku)}/primary-image`, {method: "POST", body: form});
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
        status("imageStatus", "Качено в retry опашката. Изображението ще се появи след обработка.", "success");
        el("replaceImage").value = "";
        waitForImageUpdate(id, oldVersion, selectedAtRequest);
    } catch (error) {
        status("imageStatus", `Качването не е потвърдено: ${error.message}. Опитайте отново.`, "error");
    } finally { el("replaceImageButton").disabled = false; }
};
try {
    adjustments = createAdjustments(sessionStorage);
    if (adjustments.pending) {
        status("adjustStatus", `Има непотвърдена корекция за inventory ID ${adjustments.pending.productId}. Проверете историята или повторете същата заявка.`, "error");
    }
} catch (error) {
    status("adjustStatus", `Ръчните корекции са блокирани: ${error.message}`, "error");
}
lockAdjustment();
loadProducts();

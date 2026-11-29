async function loadFooter() {
    const container = document.getElementById("site-footer");

    if (!container) return;

    try {
        const response = await fetch("/footer.html");

        if (!response.ok) {
            throw new Error("Footer loading failed");
        }

        container.innerHTML = await response.text();

    } catch (error) {
        console.error("Error loading footer:", error);
    }
}

loadFooter();
for (const picker of document.querySelectorAll("input[type=file][data-target]")) {
    const body = document.getElementById(picker.dataset.target);
    if (!body) continue;
    picker.addEventListener("change", async () => {
        const file = picker.files[0];
        if (!file) return;
        if (file.size > 5 * 1024 * 1024) {
            picker.value = "";
            body.setCustomValidity("Maximum capture size is 5 MiB. Use a shorter slice.");
            body.reportValidity();
            return;
        }
        try {
            body.value = await file.text();
            body.setCustomValidity("");
        } catch {
            body.setCustomValidity("Could not read the file. Paste the capture text instead.");
            body.reportValidity();
        }
    });
    body.addEventListener("input", () => body.setCustomValidity(""));
}

function attachPasswordVisibilityToggle({ input, toggle } = {}) {
    const passwordInput = typeof input === "string"
        ? document.querySelector(input)
        : input;
    const toggleButton = typeof toggle === "string"
        ? document.querySelector(toggle)
        : toggle;

    if (!passwordInput || !toggleButton) {
        console.warn("Password visibility toggle could not find its input or button.");
        return null;
    }

    // Avoid attaching duplicate click handlers if initialized more than once.
    if (toggleButton.dataset.passwordVisibilityBound === "true") {
        return toggleButton;
    }
    toggleButton.dataset.passwordVisibilityBound = "true";

    const icon = toggleButton.querySelector("i, span") || toggleButton;

    function syncToggleState() {
        const passwordIsVisible = passwordInput.type === "text";

        icon.classList.toggle("bi-eye-fill", !passwordIsVisible);
        icon.classList.toggle("bi-eye-slash-fill", passwordIsVisible);
        toggleButton.setAttribute(
            "aria-label",
            `${passwordIsVisible ? "Hide" : "Show"} ${passwordInput.name.replaceAll("_", " ")}`,
        );
        toggleButton.setAttribute("aria-pressed", String(passwordIsVisible));
    }

    toggleButton.addEventListener("click", () => {
        passwordInput.type = passwordInput.type === "password" ? "text" : "password";
        syncToggleState();
    });

    syncToggleState();
    return toggleButton;
}

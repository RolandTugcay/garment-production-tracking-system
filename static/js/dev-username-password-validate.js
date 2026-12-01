function isValidUsername(username) {
    if (typeof username !== "string") return false;

    // 8–15 characters; letters, numbers, hyphens, and dots.
    return /^[A-Za-z0-9](?:[A-Za-z0-9._-]{6,13})[A-Za-z0-9]$/.test(username);
}

function isValidUserPassword(password) {
    if (typeof password !== "string") return false;

    // 8–64 printable ASCII characters, with no whitespace.
    // This includes letters, numbers, and common symbols.
    return /^[!-~]{8,64}$/.test(password);
}

function resolveValidatorElement(value) {
    if (typeof value === "string") return document.querySelector(value);
    return value || null;
}

function showValidationResult(input, feedback, valid, validMessage, invalidMessage) {
    input.classList.toggle("is-valid", valid);
    input.classList.toggle("is-invalid", !valid);

    if (feedback) {
        feedback.textContent = valid ? validMessage : invalidMessage;
        feedback.className = `feedback ${valid ? "valid" : "invalid"}`;
    }
}

function clearValidationResult(input, feedback) {
    input.classList.remove("is-valid", "is-invalid");

    if (feedback) {
        feedback.textContent = "";
        feedback.className = "feedback";
    }
}

// Attach live username validation independently from password validation.
function attachUsernameValidator(options = {}) {
    const input = resolveValidatorElement(options.usernameInput ?? options.input);
    const feedback = resolveValidatorElement(
        options.usernameFeedback ?? options.feedback,
    );
    const form = resolveValidatorElement(options.form) || input?.form;

    if (!input) {
        console.warn("Username validator could not find its input field.");
        return null;
    }

    function validateUsername() {
        const valid = isValidUsername(input.value);
        showValidationResult(
            input,
            feedback,
            valid,
            "Username format is valid.",
            "Use 8–15 characters: letters, numbers, hyphens, underscore and dots. No spaces.",
        );
        return valid;
    }

    function reset() {
        clearValidationResult(input, feedback);
    }

    input.addEventListener("input", validateUsername);

    if (form && options.validateOnSubmit !== false) {
        form.addEventListener("submit", (event) => {
            if (!validateUsername()) {
                event.preventDefault();
                input.focus();
            }
        });
    }

    return { input, validate: validateUsername, reset };
}

// Attach live password validation independently from username validation.
function attachPasswordValidator(options = {}) {
    const input = resolveValidatorElement(options.passwordInput ?? options.input);
    const feedback = resolveValidatorElement(
        options.passwordFeedback ?? options.feedback,
    );
    const form = resolveValidatorElement(options.form) || input?.form;

    if (!input) {
        console.warn("Password validator could not find its input field.");
        return null;
    }

    function validatePassword() {
        const value = input.value;

        // Password is optional while editing an account.
        if (!value && !input.required) {
            clearValidationResult(input, feedback);
            return true;
        }

        const valid = isValidUserPassword(value);
        showValidationResult(
            input,
            feedback,
            valid,
            "Password format is valid.",
            "Use 8–64 characters: letters, numbers, and symbols are allowed. No spaces.",
        );
        return valid;
    }

    function reset() {
        clearValidationResult(input, feedback);
    }

    input.addEventListener("input", validatePassword);

    if (form && options.validateOnSubmit !== false) {
        form.addEventListener("submit", (event) => {
            if (!validatePassword()) {
                event.preventDefault();
                input.focus();
            }
        });
    }

    return { input, validate: validatePassword, reset };
}


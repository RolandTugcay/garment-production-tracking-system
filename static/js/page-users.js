document
    .querySelectorAll('[data-bs-target="#modal-save-user"]')
    .forEach((button) => {
        const saveForm = document.getElementById("user-form-save");
        const workerInput = document.getElementById("new-worker");
        const usernameInput = document.getElementById("new-user-username");
        const passwordInput = document.getElementById("new-user-password");
        const passwordLb = document.getElementById("lb-new-user-password");
        const passwordToggle = document.getElementById("toggle-new-user-password");
        const passwordWarning = document.getElementById("new-user-password-warning");
        const roleInput = document.getElementById("new-user-role");
        const statusInput = document.getElementById("new-user-status");
        const statusRow = document.getElementById("new-user-role-status-row");
        const title = document.getElementById("modal-save-user-label");

        if (
            !saveForm ||
            !workerInput ||
            !usernameInput ||
            !passwordInput ||
            !passwordLb ||
            !passwordToggle ||
            !passwordWarning ||
            !roleInput ||
            !statusInput ||
            !statusRow ||
            !title
        ) {
            return;
        }

        button.addEventListener("click", () => {
            const editUrl = button.dataset.editUrl;

            // Remove a temporary option left by a prior edit of an inactive worker.
            workerInput
                .querySelectorAll("option[data-current-worker-option]")
                .forEach((option) => option.remove());

            saveForm.reset();
            passwordInput.disabled = false;
            passwordInput.readOnly = false;
            passwordInput.hidden = false;
            passwordLb.hidden = false;
            passwordWarning.hidden = false;
            passwordToggle.hidden = false;
            statusRow.className = "modal-body-row pt-4";
            passwordInput.value = "";

            if (editUrl) {
                saveForm.action = editUrl;
                const workerId = button.dataset.userWorkerId || "";

                // Preserve an existing inactive worker assignment in the select.
                if (
                    workerId &&
                    !Array.from(workerInput.options).some(
                        (option) => option.value === workerId
                    )
                ) {
                    const workerOption = document.createElement("option");
                    workerOption.value = workerId;
                    workerOption.textContent =
                        `${button.dataset.userWorkerLabel || "Assigned worker"} (inactive)`;
                    workerOption.dataset.currentWorkerOption = "true";
                    workerInput.add(workerOption);
                }

                workerInput.value = workerId;
                usernameInput.value = button.dataset.userUsername || "";
                roleInput.value = button.dataset.userRole || "";
                statusInput.value = button.dataset.userStatus || "";

                passwordInput.required = false;
                passwordInput.hidden = true;
                passwordLb.hidden = true;
                passwordWarning.hidden = true;
                passwordToggle.hidden = true;
                statusRow.className = "modal-body-row";
                title.textContent = "Edit user";
            } else {
                saveForm.action = saveForm.dataset.createUrl;
                title.textContent = "Add new user";

                passwordInput.required = true;
                passwordInput.hidden = false;
                passwordLb.hidden = false;
                passwordWarning.hidden = false;
                passwordToggle.hidden = false;
                roleInput.value = "User";
                statusInput.value = "Active";
                statusRow.className = "modal-body-row pt-4";
            }

            usernameValidator?.reset();
            passwordValidator?.reset();
        });
    });

document
    .querySelectorAll('[data-bs-target="#modal-delete-user"]')
    .forEach((deleteButton) => {
        const deleteForm = document.getElementById("user-form-del");
        const deleteMessage = document.getElementById(
            "modal-delete-user-message"
        );

        if (!deleteForm || !deleteMessage) return;

        deleteButton.addEventListener("click", () => {
            deleteForm.reset();
            deleteForm.action = deleteButton.dataset.deleteUrl || "#";

            const username = deleteButton.dataset.userUsername || "this user";
            deleteMessage.textContent =
                `Are you sure you want to delete ${username}?`;
        });
    });

document
    .querySelectorAll('[data-bs-target="#modal-reset-password"]')
    .forEach((resetButton) => {
        const resetForm = document.getElementById("user-form-reset-password");
        const usernameInput = document.getElementById("reset-pw-username");
        const passwordInput = document.getElementById("reset-pw-password");

        if (!resetForm || !usernameInput || !passwordInput) return;

        usernameInput.readOnly = true;
        usernameInput.disabled = true;

        resetButton.addEventListener("click", () => {
            resetForm.reset();
            resetForm.action = resetButton.dataset.resetPasswordUrl || "#";
            usernameInput.value = resetButton.dataset.userUsername || "";
            passwordInput.value = "";
        });
    });

const userSaveForm = document.getElementById("user-form-save");

const usernameValidator = attachUsernameValidator({
    form: userSaveForm,
    usernameInput: "#new-user-username",
    usernameFeedback: "#usernameFeedback",
    validateOnSubmit: false,
});

const passwordValidator = attachPasswordValidator({
    form: userSaveForm,
    passwordInput: "#new-user-password",
    passwordFeedback: "#passwordFeedback",
    validateOnSubmit: false,
});

const passwordValidatorReset = attachPasswordValidator({
    form: userSaveForm,
    passwordInput: "#reset-pw-password",
    passwordFeedback: "#passwordFeedback",
    validateOnSubmit: false,
});

if (userSaveForm && usernameValidator && passwordValidator) {
    userSaveForm.addEventListener("submit", (event) => {
        const usernameValid = usernameValidator.validate();
        const passwordValid = passwordValidator.validate();

        if (!usernameValid || !passwordValid) {
            event.preventDefault();
            (usernameValid ? passwordValidator.input : usernameValidator.input).focus();
        }
    });
}

document.addEventListener("DOMContentLoaded", () => {
    attachPasswordVisibilityToggle({
        input: "#new-user-password",
        toggle: "#toggle-new-user-password",
    });

    attachPasswordVisibilityToggle({
        input: "#reset-pw-password",
        toggle: "#toggle-reset-pw-password",
    });
});
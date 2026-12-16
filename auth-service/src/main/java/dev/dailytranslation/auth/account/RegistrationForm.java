package dev.dailytranslation.auth.account;

import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public class RegistrationForm {

    @NotBlank(message = "Enter your email")
    @Email(message = "That doesn't look like an email address")
    @Size(max = 255)
    private String email;

    @NotBlank(message = "Choose a password")
    @Size(max = 128, message = "Passwords can be up to 128 characters")
    private String password;

    private String confirmPassword;

    public String getEmail() { return email; }
    public void setEmail(String email) { this.email = email; }
    public String getPassword() { return password; }
    public void setPassword(String password) { this.password = password; }
    public String getConfirmPassword() { return confirmPassword; }
    public void setConfirmPassword(String confirmPassword) { this.confirmPassword = confirmPassword; }
}

package dev.dailytranslation.auth.account;

import dev.dailytranslation.auth.config.AuthProperties;
import jakarta.validation.Valid;

import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.validation.BindingResult;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.PostMapping;

/**
 * Sign-up with email and password. After registering, the person signs in as usual; if they came
 * from a client app, Spring's saved request sends them back into that app's sign-in flow.
 */
@Controller
public class RegistrationController {

    private final AccountRepository accounts;
    private final PasswordEncoder passwordEncoder;
    private final AuthProperties props;

    public RegistrationController(AccountRepository accounts, PasswordEncoder passwordEncoder, AuthProperties props) {
        this.accounts = accounts;
        this.passwordEncoder = passwordEncoder;
        this.props = props;
    }

    @GetMapping("/register")
    String form(Model model) {
        model.addAttribute("form", new RegistrationForm());
        model.addAttribute("minPasswordLength", props.minPasswordLength());
        return "register";
    }

    @PostMapping("/register")
    String register(@Valid @ModelAttribute("form") RegistrationForm form, BindingResult result, Model model) {
        model.addAttribute("minPasswordLength", props.minPasswordLength());
        String password = form.getPassword() == null ? "" : form.getPassword();
        if (!result.hasFieldErrors("password") && password.length() < props.minPasswordLength()) {
            result.rejectValue("password", "short", "Use at least " + props.minPasswordLength() + " characters");
        }
        if (!password.equals(form.getConfirmPassword())) {
            result.rejectValue("confirmPassword", "mismatch", "The passwords don't match");
        }
        if (result.hasErrors()) {
            return "register";
        }
        try {
            accounts.create(form.getEmail(), passwordEncoder.encode(password));
        } catch (AccountRepository.EmailTakenException e) {
            result.rejectValue("email", "taken", "There's already an account with that email. Try signing in.");
            return "register";
        }
        return "redirect:/login?registered";
    }
}

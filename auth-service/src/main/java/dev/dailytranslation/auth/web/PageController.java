package dev.dailytranslation.auth.web;

import java.security.Principal;

import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.GetMapping;

@Controller
public class PageController {

    @GetMapping("/login")
    String login() {
        return "login";
    }

    @GetMapping("/ott/sent")
    String linkSent() {
        return "ott-sent";
    }

    /** The account page: who you're signed in as, add a passkey, sign out. */
    @GetMapping("/")
    String account(Principal principal, Model model) {
        model.addAttribute("email", principal.getName());
        return "account";
    }
}

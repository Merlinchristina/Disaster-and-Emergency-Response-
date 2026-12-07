/**
 * Unit tests for error message extraction and email format validation helpers.
 * Runs via tsx/node or standalone test runner.
 */

import { extractErrorMessage, isValidEmailFormat } from "./errorUtils";

function assertEqual(actual: unknown, expected: unknown, testName: string) {
  if (actual !== expected) {
    throw new Error(`FAIL [${testName}]: expected "${expected}", got "${actual}"`);
  }
  console.log(`PASS: ${testName}`);
}

// 1. Plain string error
assertEqual(
  extractErrorMessage("Invalid credentials provided."),
  "Invalid credentials provided.",
  "Plain string error"
);

// 2. FastAPI validation error with array of detail objects (The bug reported by the user)
const fastapiValidationError = {
  detail: [
    {
      type: "value_error",
      loc: ["body", "email"],
      msg: "Value error, Enter a valid email address.",
      input: "#dhanush456@gmail.com",
    },
  ],
};
assertEqual(
  extractErrorMessage(fastapiValidationError),
  "Enter a valid email address.",
  "FastAPI detail array extracted into user-friendly message"
);

// 3. FastAPI multiple validation errors
const fastapiMultiError = {
  detail: [
    {
      type: "value_error",
      loc: ["body", "email"],
      msg: "Value error, Enter a valid email address.",
    },
    {
      type: "string_too_short",
      loc: ["body", "password"],
      msg: "Password must contain at least 8 characters.",
    },
  ],
};
assertEqual(
  extractErrorMessage(fastapiMultiError),
  "Enter a valid email address.. Password must contain at least 8 characters.",
  "FastAPI multi-detail formatted cleanly"
);

// 4. Standard object with string detail
const simpleDetailError = { detail: "An account with this email address already exists." };
assertEqual(
  extractErrorMessage(simpleDetailError),
  "An account with this email address already exists.",
  "Object with string detail"
);

// 5. Axios-style response error object
const axiosError = {
  response: {
    data: {
      detail: "Session expired or invalid.",
    },
  },
};
assertEqual(
  extractErrorMessage(axiosError),
  "Session expired or invalid.",
  "Axios-style error structure"
);

// 6. Generic JS Error object
assertEqual(
  extractErrorMessage(new Error("Network connection lost")),
  "Network connection lost",
  "Standard JavaScript Error"
);

// 7. Sanitization prevents [object Object] and internal details
assertEqual(
  extractErrorMessage({ random: "structure" }, "Default fallback message"),
  "Default fallback message",
  "Fallback used for arbitrary object without error keys"
);
assertEqual(
  extractErrorMessage("[object Object]", "Default fallback"),
  "Invalid request or validation failed. Please check your inputs.",
  "Replaces accidental [object Object] string"
);

// 8. Email format validation tests
assertEqual(isValidEmailFormat("#dhanush456@gmail.com"), false, "Rejects email with leading '#'");
assertEqual(isValidEmailFormat("@gmail.com"), false, "Rejects missing username");
assertEqual(isValidEmailFormat("dhanush@"), false, "Rejects missing domain");
assertEqual(isValidEmailFormat("dhanush@gmail"), false, "Rejects domain without TLD");
assertEqual(isValidEmailFormat("dhanush..kumar@gmail.com"), false, "Rejects double dots in username");
assertEqual(isValidEmailFormat("dhanush@gmail..com"), false, "Rejects double dots in domain");
assertEqual(isValidEmailFormat(""), false, "Rejects empty string");
assertEqual(isValidEmailFormat("   "), false, "Rejects whitespace-only string");

assertEqual(isValidEmailFormat("officer@tn.resq.in"), true, "Accepts officer@tn.resq.in");
assertEqual(isValidEmailFormat("dhanush456@gmail.com"), true, "Accepts valid dhanush456@gmail.com");
assertEqual(isValidEmailFormat("rescue.team_01+dispatch@gov.in"), true, "Accepts valid complex email");

console.log("\nAll errorUtils unit tests passed successfully!");

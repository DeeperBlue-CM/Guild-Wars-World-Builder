//! The exact bytes of Python `json.dumps(value, sort_keys=True,
//! separators=(",", ":"), allow_nan=False)` with the default `ensure_ascii`.
//!
//! The session writer compares whole objects byte for byte, so this reader
//! re-encodes every parsed object and rejects anything that differs: hidden
//! whitespace, key order, duplicate keys, escapes and number spelling.
use serde_json::{Number, Value};
use std::fmt::Write;

pub(super) fn canonical(value: &Value) -> Vec<u8> {
    let mut out = String::new();
    write_value(value, &mut out);
    out.into_bytes()
}

fn write_value(value: &Value, out: &mut String) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Number(n) => write_number(n, out),
        Value::String(s) => write_string(s, out),
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_value(item, out);
            }
            out.push(']');
        }
        Value::Object(map) => {
            // Python sorts by code point, which is the UTF-8 byte order.
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort_unstable();
            out.push('{');
            for (i, key) in keys.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_string(key, out);
                out.push(':');
                write_value(&map[key], out);
            }
            out.push('}');
        }
    }
}

fn write_number(n: &Number, out: &mut String) {
    if let Some(u) = n.as_u64() {
        let _ = write!(out, "{u}");
    } else if let Some(i) = n.as_i64() {
        let _ = write!(out, "{i}");
    } else if let Some(f) = n.as_f64() {
        out.push_str(&py_float(f));
    }
}

/// Split Rust `{:e}` output of a non-negative float into digits and exponent.
fn scientific(formatted: &str) -> (Vec<u8>, i32) {
    let (mantissa, exponent) = formatted.split_once('e').unwrap_or((formatted, "0"));
    let digits = mantissa.bytes().filter(|b| *b != b'.').collect();
    (digits, exponent.parse().unwrap_or(0))
}

/// Shortest round-trip digits as CPython chooses them. Rust prints the same
/// shortest length, but when the exact value lies halfway between two
/// shortest candidates CPython (David Gay's dtoa) keeps the even one.
fn shortest(f: f64) -> (Vec<u8>, i32) {
    let (digits, exponent) = scientific(&format!("{f:e}"));
    let n = digits.len();
    let tie = |text: &str| {
        let (wide, wide_exponent) = scientific(text);
        (wide_exponent == exponent
            && wide.get(n) == Some(&b'5')
            && wide[n + 1..].iter().all(|d| *d == b'0'))
        .then_some(wide)
    };
    // Cheap screen first, then the exact expansion (at most 767 digits).
    let Some(exact) = tie(&format!("{f:.*e}", n + 20)).and_then(|_| tie(&format!("{f:.800e}")))
    else {
        return (digits, exponent);
    };
    let mut candidate = exact[..n].to_vec();
    if candidate[n - 1] % 2 == 1 {
        // Round the odd lower candidate up to the even neighbour.
        let mut i = n;
        while i > 0 {
            i -= 1;
            if candidate[i] == b'9' {
                candidate[i] = b'0';
            } else {
                candidate[i] += 1;
                break;
            }
        }
        if candidate.iter().all(|d| *d == b'0') {
            return (digits, exponent);
        }
    }
    let text = format!(
        "{}.{}e{exponent}",
        candidate[0] as char,
        String::from_utf8_lossy(&candidate[1..])
    );
    if text.parse::<f64>() == Ok(f) {
        (candidate, exponent)
    } else {
        (digits, exponent)
    }
}

/// Python `float.__repr__`: the shortest round-trip digits, positional when
/// the decimal exponent lies in [-4, 16), otherwise `d.ddde±XX`.
pub(super) fn py_float(f: f64) -> String {
    if !f.is_finite() {
        // allow_nan=False: never produced. An impossible spelling never matches.
        return String::from("NaN");
    }
    let (digits, exponent) = shortest(f.abs());
    let digits = String::from_utf8_lossy(&digits).into_owned();
    let decpt = exponent + 1;
    let mut out = String::new();
    if f.is_sign_negative() {
        out.push('-');
    }
    let len = digits.len() as i32;
    if decpt <= -4 || decpt > 16 {
        out.push_str(&digits[..1]);
        if len > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        let sign = if exponent < 0 { '-' } else { '+' };
        let _ = write!(out, "e{sign}{:02}", exponent.unsigned_abs());
    } else if decpt <= 0 {
        out.push_str("0.");
        out.extend(std::iter::repeat_n('0', (-decpt) as usize));
        out.push_str(&digits);
    } else if decpt >= len {
        out.push_str(&digits);
        out.extend(std::iter::repeat_n('0', (decpt - len) as usize));
        out.push_str(".0");
    } else {
        out.push_str(&digits[..decpt as usize]);
        out.push('.');
        out.push_str(&digits[decpt as usize..]);
    }
    out
}

fn write_string(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            ' '..='~' => out.push(c),
            _ => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    let _ = write!(out, "\\u{unit:04x}");
                }
            }
        }
    }
    out.push('"');
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn floats_follow_python_repr() {
        // Each pair was printed by CPython 3 repr().
        for (value, python) in [
            (0.0, "0.0"),
            (-0.0, "-0.0"),
            (1.0, "1.0"),
            (0.5, "0.5"),
            (-1000.0, "-1000.0"),
            (0.1, "0.1"),
            (0.6, "0.6"),
            (-0.05, "-0.05"),
            (1.0 / 3.0, "0.3333333333333333"),
            (1e15, "1000000000000000.0"),
            (1234567890123456.0, "1234567890123456.0"),
            (1e16, "1e+16"),
            (1.5e16, "1.5e+16"),
            (1e22, "1e+22"),
            (1e100, "1e+100"),
            (0.0001, "0.0001"),
            (0.00012, "0.00012"),
            (0.00001, "1e-05"),
            (1.5e-7, "1.5e-07"),
            (5e-324, "5e-324"),
            (f64::MAX, "1.7976931348623157e+308"),
            (f64::MIN_POSITIVE, "2.2250738585072014e-308"),
            (123.456, "123.456"),
            (9007199254740993.0, "9007199254740992.0"),
            (1.8446744073709552e19, "1.8446744073709552e+19"),
            // Exact halfway between two shortest candidates: CPython keeps the even digit.
            (-(92665837461519.0 + 0.125), "-92665837461519.12"),
        ] {
            assert_eq!(py_float(value), python, "{value:e}");
        }
    }

    #[test]
    fn strings_and_objects_follow_python_dumps() {
        let value =
            json!({"b": [1, -2, 2.5, null, true], "a": "\u{e9}\"\\\n\u{1}\u{7f}\u{1f600}/"});
        assert_eq!(
            String::from_utf8(canonical(&value)).unwrap(),
            "{\"a\":\"\\u00e9\\\"\\\\\\n\\u0001\\u007f\\ud83d\\ude00/\",\"b\":[1,-2,2.5,null,true]}"
        );
    }
}

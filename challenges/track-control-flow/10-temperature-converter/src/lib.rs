pub fn convert_temperature(value: f64, from_unit: &str, to_unit: &str) -> Result<f64, String> {
    let celsius = match from_unit {
        "C" => value,
        "F" => (value - 32.0) * 5.0 / 9.0,
        "K" => value - 273.15,
        _ => return Err("Invalid unit".to_string()),
    };

    if from_unit == to_unit {
        return Ok(value);
    }

    match to_unit {
        "C" => Ok(celsius),
        "F" => Ok(celsius * 9.0 / 5.0 + 32.0),
        "K" => Ok(celsius + 273.15),
        _ => Err("Invalid unit".to_string()),
    }
}

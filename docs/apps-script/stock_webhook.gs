var HOJA = "catalogo";

function norm_(v) {
  return String(v).normalize("NFD").replace(/[̀-ͯ]/g, "").trim().toLowerCase();
}

function respond_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function doPost(e) {
  var body;
  try {
    body = JSON.parse(e.postData.contents);
  } catch (err) {
    return respond_({ ok: false, error: "json" });
  }
  var token = PropertiesService.getScriptProperties().getProperty("STOCK_WEBHOOK_TOKEN");
  if (!token || body.token !== token) {
    return respond_({ ok: false, error: "token" });
  }
  var lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    var sheet = SpreadsheetApp.getActive().getSheetByName(HOJA);
    var values = sheet.getDataRange().getValues();
    var head = values[0].map(norm_);
    var iModelo = head.indexOf("modelo");
    var iColor = head.indexOf("color");
    var iTalle = head.indexOf("talle");
    var iUnidades = head.indexOf("unidades");
    if (iModelo < 0 || iColor < 0 || iTalle < 0 || iUnidades < 0) {
      return respond_({ ok: false, error: "columnas" });
    }
    var aplicados = [];
    var faltantes = [];
    (body.items || []).forEach(function (item) {
      var fila = -1;
      for (var r = 1; r < values.length; r++) {
        if (norm_(values[r][iModelo]) === norm_(item.modelo) &&
            norm_(values[r][iColor]) === norm_(item.color) &&
            norm_(values[r][iTalle]) === norm_(item.talle)) {
          fila = r;
          break;
        }
      }
      var actual = fila < 0 ? 0 : Number(values[fila][iUnidades]);
      if (fila < 0 || actual < item.cantidad) {
        faltantes.push(item);
        return;
      }
      values[fila][iUnidades] = actual - item.cantidad;
      sheet.getRange(fila + 1, iUnidades + 1).setValue(actual - item.cantidad);
      aplicados.push(item);
    });
    SpreadsheetApp.flush();
    return respond_({ ok: true, aplicados: aplicados, faltantes: faltantes });
  } finally {
    lock.releaseLock();
  }
}

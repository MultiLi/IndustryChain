ObjC.import('Foundation');
ObjC.import('PDFKit');

// macOS 原生 PDFKit 文本层抽取。由 ic/raw.py 通过 osascript 调用：
//   osascript -l JavaScript ic/pdfkit_extract.js <pdf_path>
// 输出 JSON：{ok:true,pages:[每页文本]} 或 {ok:false,error:"..."}。
// 只读原件，不改 PDF；扫描件（无文本层）返回空页由调用方判定。
function run(argv) {
  if (argv.length !== 1) {
    return JSON.stringify({ ok: false, error: 'PDFKit helper 需要且只需要一个 PDF 路径参数' });
  }
  var path = argv[0];
  var url = $.NSURL.fileURLWithPath(path);
  var doc = $.PDFDocument.alloc.initWithURL(url);
  if (!doc || doc.isNil()) {
    return JSON.stringify({ ok: false, error: 'PDFKit 无法打开该文件：不是有效 PDF 或已损坏' });
  }
  if (Boolean(doc.isLocked)) {
    return JSON.stringify({ ok: false, error: 'PDF 已加密且需要打开密码，无法抽取文本；请提供无密码版本' });
  }
  var pages = [];
  var count = Number(doc.pageCount);
  for (var i = 0; i < count; i++) {
    var page = doc.pageAtIndex(i);
    var s = page ? page.string : null;
    pages.push(s && !s.isNil() ? ObjC.unwrap(s) : '');
  }
  return JSON.stringify({ ok: true, pages: pages, encrypted: Boolean(doc.isEncrypted) });
}

/**
 * Well-Led Network: call briefs as Google Docs.
 * Deployed as a web app in kajidoricollective@gmail.com (Execute as: Me, Who has access: Anyone).
 * Render (wln-replies) posts {key, title, text} when someone books a call; this makes the Doc in the
 * "Call briefs" Drive folder, emails Yeukai the link, and returns {url}.
 * Set the Script Property KEY to the same value as DOCS_HOOK_KEY in Render.
 */
var NOTIFY = ['kajidoricollective@gmail.com', 'yeukai01@gmail.com'];

function doPost(e) {
  var d = JSON.parse(e.postData.contents || '{}');
  if (d.key !== PropertiesService.getScriptProperties().getProperty('KEY')) {
    return out({error: 'bad key'});
  }
  var folders = DriveApp.getFoldersByName('Call briefs');
  var folder = folders.hasNext() ? folders.next() : DriveApp.createFolder('Call briefs');
  var doc = DocumentApp.create(d.title || 'Call brief');
  var body = doc.getBody();
  String(d.text || '').split('\n').forEach(function (line) {
    var p = body.appendParagraph(line);
    if (/^[A-Z][A-Z ,'()]+$/.test(line.trim()) && line.trim().length > 3) {
      p.setHeading(DocumentApp.ParagraphHeading.HEADING2);
    }
  });
  body.getParagraphs()[0].setHeading(DocumentApp.ParagraphHeading.HEADING1);
  doc.saveAndClose();
  var file = DriveApp.getFileById(doc.getId());
  folder.addFile(file);
  DriveApp.getRootFolder().removeFile(file);
  MailApp.sendEmail(NOTIFY.join(','), 'New call booked: ' + (d.title || '').replace('Call brief: ', ''),
    'A call has been booked. Your brief, with every email you have exchanged, is here:\n\n' + doc.getUrl());
  return out({url: doc.getUrl()});
}

function out(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

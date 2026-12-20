BlueToBlack | Windows build kit

1. Extract all files to a writable local folder. Use Windows x64 with
   Python 3.12 x64 (include Tcl/Tk and the launcher) and internet access.
2. Double-click Build-EXE.bat. Wait for SUCCESS. The build downloads
   dependencies into .build-env and checks the bundled example.
3. Open dist\BlueToBlack.exe. Select mixed.pdf and save a new PDF.
   Check the paragraphs and table. Blue words should turn black.
   The blue line and green footer should keep their colours.
4. Test on a customer-like Windows PC before distributing the EXE.
   The build is unsigned. Follow your company's software approval and
   signing process. Customers can run the EXE offline without Python.

Works on text using direct RGB fill colours on PDF pages. Some blue-like
shades may also match. Scans, nested forms and some colour spaces may
remain unchanged. Password-protected PDFs are unsupported. Use copies
of unsigned files. Editing a signed PDF can invalidate its signature.

//! Installing an update from About. The engine downloads the installer (update.py); it runs only
//! when Windows says it is signed by ZachCap's publisher and unchanged since, and it is a newer
//! version than this one.

use std::ffi::c_void;
use std::fmt;
use std::os::windows::ffi::OsStrExt;
use std::path::Path;

/// Whose signature an update has to carry: the signing certificate's common name. Certum gives
/// an open-source developer a certificate in their own name, after checking who they are.
pub const PUBLISHER: &str = "Open Source Developer Zachary Snow";

/// A version as (major, minor, patch).
pub type Version = (u32, u32, u32);

/// Why an update isn't run.
#[derive(Debug, PartialEq, Eq)]
pub enum Refusal {
    NotSigned,
    /// Windows didn't accept the signature, and why.
    Untrusted(String),
    /// Signed, by someone else.
    OtherPublisher(String),
    NoVersion,
    NotNewer {
        found: Version,
        current: Version,
    },
}

impl fmt::Display for Refusal {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let shown = |(major, minor, patch): &Version| format!("{major}.{minor}.{patch}");
        match self {
            Refusal::NotSigned => write!(f, "The update isn't signed, so it wasn't installed"),
            Refusal::Untrusted(why) => {
                write!(f, "Windows didn't accept the update's signature: {why}")
            }
            Refusal::OtherPublisher(name) => write!(
                f,
                "The update is signed by {name}, not by ZachCap's publisher, so it wasn't installed"
            ),
            Refusal::NoVersion => write!(
                f,
                "The update has no version number, so it wasn't installed"
            ),
            Refusal::NotNewer { found, current } => write!(
                f,
                "The update is version {}, not newer than this one ({}), so it wasn't installed",
                shown(found),
                shown(current)
            ),
        }
    }
}

fn wide(path: &Path) -> Vec<u16> {
    path.as_os_str()
        .encode_wide()
        .chain(std::iter::once(0))
        .collect()
}

/// Whether the installer at `path` may run: signed by PUBLISHER, unchanged since, and newer than
/// `current`. Its version, when it may.
pub fn check(path: &Path, current: Version) -> Result<Version, Refusal> {
    let name = signer(path)?;
    if name != PUBLISHER {
        return Err(Refusal::OtherPublisher(name));
    }
    let found = file_version(path).ok_or(Refusal::NoVersion)?;
    if found <= current {
        return Err(Refusal::NotNewer { found, current });
    }
    Ok(found)
}

/// The common name of the certificate that signed `path`, once Windows has checked the signature
/// in it: that the file is unchanged since it was signed, and that the certificate leads to a
/// root this PC trusts and none on the way was revoked. A file signed only in a Windows catalog
/// counts as unsigned.
pub fn signer(path: &Path) -> Result<String, Refusal> {
    use windows_sys::Win32::Foundation::{
        CERT_E_CHAINING, CERT_E_EXPIRED, CERT_E_REVOKED, CERT_E_UNTRUSTEDROOT,
        CRYPT_E_NO_REVOCATION_CHECK, CRYPT_E_REVOCATION_OFFLINE, TRUST_E_BAD_DIGEST,
        TRUST_E_EXPLICIT_DISTRUST, TRUST_E_NOSIGNATURE, TRUST_E_SUBJECT_FORM_UNKNOWN,
    };
    use windows_sys::Win32::Security::WinTrust::{
        WINTRUST_ACTION_GENERIC_VERIFY_V2, WINTRUST_DATA, WINTRUST_DATA_0, WINTRUST_FILE_INFO,
        WTD_CHOICE_FILE, WTD_REVOCATION_CHECK_CHAIN_EXCLUDE_ROOT, WTD_REVOKE_WHOLECHAIN,
        WTD_STATEACTION_CLOSE, WTD_STATEACTION_VERIFY, WTD_UI_NONE, WinVerifyTrust,
    };

    let name = wide(path);
    let mut file = WINTRUST_FILE_INFO {
        cbStruct: std::mem::size_of::<WINTRUST_FILE_INFO>() as u32,
        pcwszFilePath: name.as_ptr(),
        ..Default::default()
    };
    let mut data = WINTRUST_DATA {
        cbStruct: std::mem::size_of::<WINTRUST_DATA>() as u32,
        dwUIChoice: WTD_UI_NONE,
        fdwRevocationChecks: WTD_REVOKE_WHOLECHAIN,
        dwUnionChoice: WTD_CHOICE_FILE,
        Anonymous: WINTRUST_DATA_0 { pFile: &mut file },
        dwStateAction: WTD_STATEACTION_VERIFY,
        dwProvFlags: WTD_REVOCATION_CHECK_CHAIN_EXCLUDE_ROOT,
        ..Default::default()
    };
    let mut action = WINTRUST_ACTION_GENERIC_VERIFY_V2;
    // SAFETY: `data` and what it points to (`file`, `name`) outlive both calls; the state the
    // first call keeps is read before the second (WTD_STATEACTION_CLOSE) frees it.
    let (status, signed_by) = unsafe {
        let status = WinVerifyTrust(
            std::ptr::null_mut(),
            &mut action,
            (&mut data as *mut WINTRUST_DATA).cast(),
        );
        let signed_by = if status == 0 {
            signer_name(data.hWVTStateData)
        } else {
            None
        };
        data.dwStateAction = WTD_STATEACTION_CLOSE;
        WinVerifyTrust(
            std::ptr::null_mut(),
            &mut action,
            (&mut data as *mut WINTRUST_DATA).cast(),
        );
        (status, signed_by)
    };
    let why = match status {
        0 => {
            return signed_by
                .ok_or_else(|| Refusal::Untrusted("its signer couldn't be read".into()));
        }
        TRUST_E_NOSIGNATURE | TRUST_E_SUBJECT_FORM_UNKNOWN => return Err(Refusal::NotSigned),
        TRUST_E_BAD_DIGEST => "it was changed after it was signed".to_string(),
        CERT_E_REVOKED => "its certificate was revoked".to_string(),
        CRYPT_E_REVOCATION_OFFLINE | CRYPT_E_NO_REVOCATION_CHECK => {
            "it couldn't be checked whether its certificate was revoked. Are you online?"
                .to_string()
        }
        CERT_E_UNTRUSTEDROOT | CERT_E_CHAINING => {
            "its certificate doesn't lead to a root this PC trusts".to_string()
        }
        CERT_E_EXPIRED => "its certificate had expired when it was signed".to_string(),
        TRUST_E_EXPLICIT_DISTRUST => "this PC is set not to trust its certificate".to_string(),
        other => format!("error 0x{:08X}", other as u32),
    };
    Err(Refusal::Untrusted(why))
}

/// The common name of the certificate WinVerifyTrust found the signature made with.
///
/// SAFETY: `state` is the state data of a WinVerifyTrust call that succeeded and hasn't been
/// closed yet.
unsafe fn signer_name(state: windows_sys::Win32::Foundation::HANDLE) -> Option<String> {
    use windows_sys::Win32::Security::Cryptography::{
        CERT_NAME_ATTR_TYPE, CertGetNameStringW, szOID_COMMON_NAME,
    };
    use windows_sys::Win32::Security::WinTrust::{
        WTHelperGetProvSignerFromChain, WTHelperProvDataFromStateData,
    };

    unsafe {
        let provider = WTHelperProvDataFromStateData(state);
        if provider.is_null() {
            return None;
        }
        let signer = WTHelperGetProvSignerFromChain(provider, 0, 0, 0);
        if signer.is_null() || (*signer).csCertChain == 0 || (*signer).pasCertChain.is_null() {
            return None;
        }
        let certificate = (*(*signer).pasCertChain).pCert; // the first is the signer's own
        if certificate.is_null() {
            return None;
        }
        let mut name = [0u16; 256];
        let length = CertGetNameStringW(
            certificate,
            CERT_NAME_ATTR_TYPE,
            0,
            szOID_COMMON_NAME as *const c_void,
            name.as_mut_ptr(),
            name.len() as u32,
        ) as usize;
        // The length counts the closing zero; 1 is an empty name.
        (length > 1 && length <= name.len()).then(|| String::from_utf16_lossy(&name[..length - 1]))
    }
}

/// The product version in a program's version resource, as (major, minor, patch).
pub fn file_version(path: &Path) -> Option<Version> {
    use windows_sys::Win32::Storage::FileSystem::{
        GetFileVersionInfoSizeW, GetFileVersionInfoW, VS_FIXEDFILEINFO, VerQueryValueW,
    };

    let name = wide(path);
    let root: Vec<u16> = "\\".encode_utf16().chain(std::iter::once(0)).collect();
    // SAFETY: `block` is as big as Windows said the resource is, and the fixed part read from
    // it is checked for its size and signature first.
    unsafe {
        let mut ignored = 0u32;
        let size = GetFileVersionInfoSizeW(name.as_ptr(), &mut ignored);
        if size == 0 {
            return None;
        }
        let mut block = vec![0u8; size as usize];
        if GetFileVersionInfoW(name.as_ptr(), 0, size, block.as_mut_ptr().cast()) == 0 {
            return None;
        }
        let mut fixed: *mut c_void = std::ptr::null_mut();
        let mut length = 0u32;
        if VerQueryValueW(
            block.as_ptr().cast(),
            root.as_ptr(),
            &mut fixed,
            &mut length,
        ) == 0
            || fixed.is_null()
            || (length as usize) < std::mem::size_of::<VS_FIXEDFILEINFO>()
        {
            return None;
        }
        let fixed = std::ptr::read_unaligned(fixed as *const VS_FIXEDFILEINFO);
        if fixed.dwSignature != 0xFEEF_04BD {
            return None;
        }
        Some((
            fixed.dwProductVersionMS >> 16,
            fixed.dwProductVersionMS & 0xFFFF,
            fixed.dwProductVersionLS >> 16,
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    /// A program signed (in the file itself) by someone other than ZachCap's publisher: Edge or
    /// Git, which this PC and GitHub's Windows runners have.
    fn signed_by_someone_else() -> PathBuf {
        [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Git\cmd\git.exe",
        ]
        .iter()
        .map(PathBuf::from)
        .find(|path| path.is_file())
        .expect("Edge or Git is on this PC")
    }

    fn scratch(name: &str) -> PathBuf {
        let folder =
            std::env::temp_dir().join(format!("zachcap-update-{}-{name}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        folder.join("ZachCap-setup.exe")
    }

    #[test]
    fn an_unsigned_installer_is_refused() {
        let file = scratch("unsigned");
        std::fs::copy(std::env::current_exe().unwrap(), &file).unwrap(); // a program, unsigned
        assert_eq!(signer(&file), Err(Refusal::NotSigned));
        assert_eq!(check(&file, (0, 0, 1)), Err(Refusal::NotSigned));
        std::fs::write(&file, b"not a program").unwrap();
        assert_eq!(signer(&file), Err(Refusal::NotSigned));
        let _ = std::fs::remove_dir_all(file.parent().unwrap());
    }

    #[test]
    fn another_publisher_is_refused() {
        let other = signed_by_someone_else();
        let name = signer(&other).expect("Windows accepts its signature");
        assert!(!name.is_empty() && name != PUBLISHER, "{name}");
        assert_eq!(
            check(&other, (0, 0, 1)),
            Err(Refusal::OtherPublisher(name.clone()))
        );
        assert!(
            Refusal::OtherPublisher(name.clone())
                .to_string()
                .contains(&name)
        );
    }

    #[test]
    fn a_signed_installer_changed_since_is_refused() {
        let file = scratch("changed");
        let mut bytes = std::fs::read(signed_by_someone_else()).unwrap();
        // A letter of "This program cannot be run in DOS mode", before the PE header: covered
        // by the signature, and the program still reads as one.
        let header = u32::from_le_bytes(bytes[0x3C..0x40].try_into().unwrap()) as usize;
        assert!(header > 0x61, "a DOS stub before the PE header");
        bytes[0x60] ^= 0x20;
        std::fs::write(&file, &bytes).unwrap();
        assert_eq!(
            signer(&file),
            Err(Refusal::Untrusted(
                "it was changed after it was signed".into()
            ))
        );
        let _ = std::fs::remove_dir_all(file.parent().unwrap());
    }

    #[test]
    fn versions_are_read_from_the_program() {
        let found = file_version(&signed_by_someone_else()).expect("a version resource");
        assert!(found > (0, 0, 0), "{found:?}");
        let file = scratch("no-version");
        std::fs::write(&file, b"not a program").unwrap();
        assert_eq!(file_version(&file), None);
        let _ = std::fs::remove_dir_all(file.parent().unwrap());
        let older = Refusal::NotNewer {
            found: (0, 7, 0),
            current: (0, 8, 0),
        };
        assert_eq!(
            older.to_string(),
            "The update is version 0.7.0, not newer than this one (0.8.0), so it wasn't installed"
        );
    }
}

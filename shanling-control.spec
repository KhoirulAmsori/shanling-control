%global app_id io.github.pryid.ShanlingControl

Name:           shanling-control
Version:        1.0.0
Release:        1%{?dist}
Summary:        Control supported Shanling USB DACs and headphone amplifiers

License:        0BSD
URL:            https://github.com/pryid/shanling-control
Source0:        %{url}/archive/v%{version}/%{name}-%{version}.tar.gz

BuildArch:      noarch

BuildRequires:  python3-devel
BuildRequires:  gettext
BuildRequires:  desktop-file-utils
BuildRequires:  libappstream-glib
BuildRequires:  systemd-rpm-macros

# pyusb comes from pyproject.toml via the automatic dependency generator.
# PyGObject binds to the host GTK and is deliberately not a pip dependency,
# so it has to be named here.
Requires:       python3-gobject
Requires:       gtk4 >= 4.12
Requires:       libadwaita >= 1.6
Requires:       acl
Requires:       polkit

%description
A GTK4/libadwaita desktop application for controlling supported Shanling USB
DACs and headphone amplifiers. It discovers attached devices through sysfs
without elevated permissions, supports switching between several connected
devices, and builds its controls from each model's capabilities.

Volume is applied in hardware: the application does not attenuate PCM samples
and does not resample.

This is an independent, unofficial project. Every protocol except the UA4 one
was recovered by inspecting Eddict Player and is marked experimental until
verified on physical hardware.

%prep
%autosetup -n %{name}-%{version}

%generate_buildrequires
%pyproject_buildrequires

%build
%pyproject_wheel
./scripts/compile-translations.sh

%install
%pyproject_install
%pyproject_save_files shanling_control

install -Dpm0644 data/%{app_id}.desktop      %{buildroot}%{_datadir}/applications/%{app_id}.desktop
install -Dpm0644 data/%{app_id}.metainfo.xml %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
install -Dpm0644 data/%{app_id}.svg          %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
install -Dpm0644 data/%{app_id}.policy       %{buildroot}%{_datadir}/polkit-1/actions/%{app_id}.policy
install -Dpm0644 data/70-%{name}.rules       %{buildroot}%{_udevrulesdir}/70-%{name}.rules
install -Dpm0755 data/%{name}-authorize      %{buildroot}%{_libexecdir}/%{name}-authorize

for catalog in locale/*/LC_MESSAGES/%{name}.mo; do
    language=$(basename $(dirname $(dirname "$catalog")))
    install -Dpm0644 "$catalog" \
        %{buildroot}%{_datadir}/locale/${language}/LC_MESSAGES/%{name}.mo
done

%find_lang %{name}

%check
%{python3} -m unittest discover -s tests -v
desktop-file-validate %{buildroot}%{_datadir}/applications/%{app_id}.desktop
appstream-util validate-relax --nonet %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml

%files -f %{pyproject_files} -f %{name}.lang
%license LICENSE
%doc README.md PROTOCOL.md CHANGELOG.md CONTRIBUTING.md
%{_bindir}/%{name}
%{_datadir}/applications/%{app_id}.desktop
%{_metainfodir}/%{app_id}.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
%{_datadir}/polkit-1/actions/%{app_id}.policy
%{_udevrulesdir}/70-%{name}.rules
%{_libexecdir}/%{name}-authorize

%changelog
* Mon Jul 27 2026 pryid <pryid@users.noreply.github.com> - 1.0.0-1
- Initial package

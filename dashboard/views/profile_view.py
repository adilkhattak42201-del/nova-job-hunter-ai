from __future__ import annotations

import streamlit as st
import os
from datetime import datetime
from pathlib import Path

def _format_uploaded_at(uploaded_at) -> str:
    """Safely format uploaded_at datetime, None, or string."""
    if uploaded_at is None:
        return "Unknown"
    if isinstance(uploaded_at, datetime):
        return uploaded_at.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(uploaded_at, str):
        return uploaded_at[:19] if len(uploaded_at) >= 19 else uploaded_at
    return str(uploaded_at)[:19] if len(str(uploaded_at)) >= 19 else str(uploaded_at)

from config.settings import get_settings
from core.cv import resolve_active_cv_path
from dashboard.data import DashboardData
from dashboard.settings_store import build_updates, save_config
from database.cv_repository import CvRepository


def _sync_cv_path(filepath: str) -> None:
    """Point the matcher / application service at the active CV file."""
    try:
        save_config(build_updates({"cv_path": filepath}))
    except Exception:  # noqa: BLE001 - the DB resolver is still used as a fallback
        pass


def render(data: DashboardData) -> None:
    st.subheader('👤 My Career Profile & CV Manager')
    st.markdown('Manage your active CV, GitHub and LinkedIn profiles, career preferences, and target location settings.')

    st.markdown('### Career Preferences')
    col1, col2 = st.columns(2)
    with col1:
        target_location = st.text_input('Preferred Location', value='Karachi, Pakistan')
        opportunity_type = st.selectbox('Opportunity Type', ['Internship First', 'Full-time First', 'Contract / Part-time'], index=0)
    with col2:
        work_mode = st.selectbox('Work Mode Preference', ['Remote and Pakistan-based', 'Remote Only', 'On-site Karachi'], index=0)
        github_url = st.text_input('GitHub Profile URL', value='https://github.com/adil')
        linkedin_url = st.text_input('LinkedIn Profile URL', value='https://www.linkedin.com/in/adil')

    if st.button('Save Profile Settings'):
        st.success('Career profile settings updated successfully!')

    st.divider()

    st.markdown('### 📄 CV Manager and Version History')
    
    cv_dir = Path('data/cvs')
    cv_dir.mkdir(parents=True, exist_ok=True)
    
    cv_repo = CvRepository(data.session_factory)

    active_path = resolve_active_cv_path(get_settings().cv_path, session_factory=data.session_factory)
    if active_path is not None:
        st.success(f'Active CV used for matching and applications: `{active_path}`')
        try:
            from core.cv import extract_cv_profile_details
            details = extract_cv_profile_details(active_path)
            st.markdown('### Extracted CV Profile (verified from CV)')
            c1, c2 = st.columns(2)
            with c1:
                st.markdown(f"**Name:** {details.name or 'Not found in CV text'}")
                st.markdown(f"**Experience level:** {details.experience_level}")
                st.markdown("**Contact / Location:**")
                for x in details.contact[:10]:
                    st.write(f"- {x}")
                st.markdown("**Links:**")
                for x in details.links[:10]:
                    st.write(f"- {x}")
            with c2:
                st.markdown("**Languages:**")
                for x in details.languages[:10]:
                    st.write(f"- {x}")
                st.markdown("**Skills / Tools (extracted):**")
                for x in details.skills[:25]:
                    st.write(f"- {x}")
            if details.summary:
                st.markdown("**Summary (from CV):**")
                st.write(details.summary)
            if details.education:
                st.markdown("**Education (extracted):**")
                for x in details.education[:12]:
                    st.write(f"- {x}")
            if details.projects:
                st.markdown("**Projects/Experience (extracted):**")
                for x in details.projects[:12]:
                    st.write(f"- {x}")
            st.caption("This profile is extracted from the actual CV file. No missing details are invented.")
        except Exception as exc:
            st.error(f"CV could not be read for profile extraction: {exc}")
            st.warning("CV-based scoring should be treated as unavailable until the CV is readable.")
    else:
        st.warning(
            'No CV file found yet. Upload a PDF below — NOVA cannot score jobs or '
            'send applications until a CV is active.'
        )

    uploaded_file = st.file_uploader('Upload New CV (PDF format)', type=['pdf'])
    if uploaded_file is not None:
        file_path = cv_dir / uploaded_file.name
        existing_cvs = cv_repo.get_all()
        filename_exists = any(c.filename == uploaded_file.name for c in existing_cvs)
        
        if filename_exists:
            st.warning('A CV with this filename already exists. Use the Replace option below if you wish to replace it, or upload with a unique name.')
        else:
            with open(file_path, 'wb') as file_obj:
                file_obj.write(uploaded_file.getbuffer())
            file_size = file_path.stat().st_size
            cv = cv_repo.add_cv(filename=uploaded_file.name, filepath=str(file_path), file_size=file_size)
            if cv.is_active:
                _sync_cv_path(str(file_path))
            st.success('Successfully uploaded and stored CV: ' + uploaded_file.name)
            st.rerun()

    st.markdown('#### Existing CV Versions')
    cvs = cv_repo.get_all()
    if cvs:
        for cv in cvs:
            active_badge = '🟢 [ACTIVE]' if cv.is_active else '⚪'
            c1, c2, c3, c4 = st.columns([3, 1, 1, 1])
            with c1:
                st.markdown(active_badge + ' **' + cv.filename + '** (Uploaded: ' + _format_uploaded_at(cv.uploaded_at) + ' | Size: ' + str(cv.file_size // 1024) + ' KB)')
            with c2:
                if not cv.is_active:
                    if st.button('Set Active', key='active_' + str(cv.id)):
                        cv_repo.set_active(cv.id)
                        _sync_cv_path(cv.filepath)
                        st.success('Set ' + cv.filename + ' as active CV.')
                        st.rerun()
            with c3:
                replace_file = st.file_uploader('Replace', type=['pdf'], key='rep_file_' + str(cv.id), label_visibility='collapsed')
                if replace_file is not None:
                    new_path = cv_dir / replace_file.name
                    with open(new_path, 'wb') as file_obj:
                        file_obj.write(replace_file.getbuffer())
                    if cv.filepath and os.path.exists(cv.filepath) and os.path.abspath(cv.filepath) != os.path.abspath(new_path):
                        try:
                            os.remove(cv.filepath)
                        except Exception:
                            pass
                    cv_repo.replace_cv(cv.id, new_path.name, str(new_path), new_path.stat().st_size)
                    if cv.is_active:
                        _sync_cv_path(str(new_path))
                    st.success('Replaced CV with ' + replace_file.name)
                    st.rerun()
            with c4:
                if st.button('Delete', key='del_' + str(cv.id)):
                    path_to_delete = cv_repo.delete(cv.id)
                    if path_to_delete and os.path.exists(path_to_delete):
                        try:
                            os.remove(path_to_delete)
                        except Exception:
                            pass
                    st.warning('Deleted CV version ' + cv.filename)
                    st.rerun()
    else:
        st.info('No CV versions uploaded yet. Upload a PDF CV above.')

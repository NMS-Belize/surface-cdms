// Globals
var admin_passwords_match = false;

// Show or hide the backup data file path input based on the "Start with Backup data" choice
const backupDataPath = document.getElementById('backup-data-path');
const startWithBackupRadioButtons = document.querySelectorAll('input[name="with_data"]');

// Set the initial visibility of the backup data file path based on the default value
const initialBackupValue = document.querySelector('input[name="with_data"]:checked').value;
backupDataPath.style.display = initialBackupValue === 'yes' ? 'block' : 'none';


// Add event listeners to radio buttons
startWithBackupRadioButtons.forEach(input => {
    input.addEventListener('change', function() {
        if (this.value === 'yes') {
        backupDataPath.style.display = 'block';
        } else {
        backupDataPath.style.display = 'none';
        }
    });
});


// Function to scroll to the bottom of the page
function scrollToBottom() {
    window.scrollTo({
        top: document.body.scrollHeight,
        behavior: 'smooth'
    });
}

// Function to scroll to the top of the page
function scrollToTop() {
    window.scrollTo({
        top: 0,
        behavior: 'smooth'
    });
}


// Logic for hiding and showing passwords
const passwordInputs = document.querySelectorAll(".password-field input[type='password']");
const toggleButtons = document.querySelectorAll(".password-field .visibility-toggle");
toggleButtons.forEach((button, index) => {
    button.addEventListener("click", function() {
        const passwordInput = passwordInputs[index];
        if (passwordInput.type === "password") {
        passwordInput.type = "text";
        button.textContent = " Hide Password";
        button.classList.remove("fa-eye")
        button.classList.add("fa-eye-slash")
        } else {
        passwordInput.type = "password";
        button.textContent = " Show Password";
        button.classList.remove("fa-eye-slash")
        button.classList.add("fa-eye")
        }
    });
});


// next and continue buttons
let currentTab = 0;
const tabs = document.querySelectorAll('.tabcontent');

document.addEventListener('DOMContentLoaded', () => {
    showTab(currentTab);
    window.scrollTo(0,0);
});

// logic to display the different tabs
function showTab(n) {
    document.querySelector('.step-scroll').scrollTop = 0;
    window.displayChecks(n);
    tabs.forEach((tab, index) => {
        tab.style.display = (index === n) ? 'block' : 'none';
    });
    window.wizardState.step = n;
    if (n === 2) window.showCountries();
    // Get all elements with the ID 'submit-btn'
    var submitBtn = document.getElementById('submitBtn');

    if (currentTab == 4 && check_filled_fields()) {
        submitBtn.classList.remove('hide');
    } else {
        submitBtn.classList.add('hide');
    }

    // copying form values to the summary page when the user gets to the summary page
    if (currentTab == 4) {
        window.restoreSummary();
        const formFields = [
                            { id: 'surface_repo_path', summaryId: 'summary4' },
                            // { id: 'data_path', summaryId: 'summary5' },
                            { id: 'admin', summaryId: 'summary6' },
                            { id: 'admin_password', summaryId: 'summary7' },
                            { id: 'admin_email', summaryId: 'summary8' },
                            { id: 'map_latitude', summaryId: 'summary9' },
                            { id: 'map_longitude', summaryId: 'summary10' },
                            { id: 'map_zoom', summaryId: 'summary11' },
                            { id: 'spatial_analysis_initial_latitude', summaryId: 'summary12' },
                            { id: 'spatial_analysis_initial_longitude', summaryId: 'summary13' },
                            { id: 'spatial_analysis_final_latitude', summaryId: 'summary14' },
                            { id: 'spatial_analysis_final_longitude', summaryId: 'summary15' },
                            { id: 'wis2box_topic_hierarchy', summaryId: 'summary16' },
                            { id: 'surface_encryption_key', summaryId: 'summary17' },
                            { id: 'selected_country', summaryId: 'summary18' },
                            { id: 'surface_port', summaryId: 'summary19' },
                            { id: 'surface_database_password', summaryId: 'summary20' },
                            { id: 'surface_secret_key', summaryId: 'summary21' },
                        ];

        // "{% if install_type == 'remote' %}"
        //     formFields.push(
        //                     { id: 'host', summaryId: 'summary1' }, 
        //                     { id: 'remote_connect_password', summaryId: 'summary2' }, 
        //                     { id: 'root_password', summaryId: 'summary3' },
        //                 )
        // "{% endif %}"

        formFields.forEach(field => {
        const inputField = document.querySelector(`[name="${field.id}"]`);

        if (inputField) {
            const target = document.getElementById(field.summaryId);
            target.value = target.type === "password" ? "********" : inputField.value;
        }
        });
    }

}

// facilitate clicking the tab headers to change tabs
function selectTab(tab_id) {
    currentTab = tab_id;

    showTab(currentTab);
    window.scrollTo(0,0);

}

// control for the next button
function nextTab() {
if (currentTab < tabs.length - 1) {
    currentTab++;

    showTab(currentTab);
    window.scrollTo(0,0);
}
}

// control for the previous button
function prevTab() {
    if (currentTab > 0) {
        currentTab--;

        showTab(currentTab);
    window.scrollTo(0,0);
    }
}

// check form completion, if completed show the submit button
function check_filled_fields() {
    // reuquired entries
    var surface_install_path_entry = document.querySelector("#id_surface_repo_path").value;
    var encryption_key_entry = document.querySelector("#id_surface_encryption_key").value;
    var admin_name_entry = document.querySelector("#id_admin").value;
    var admin_email_entry = document.querySelector("#id_admin_email").value;
    var admin_password_entry = document.querySelector("#id_admin_password").value;
    var admin_confirm_password_entry = document.querySelector("#id_confirm_admin_password").value;
    var timezone_name_entry = document.querySelector("#id_timezone_name").value;
    var timezone_offset_entry = document.querySelector("#id_timezone_offset").value;
    var map_lat_entry = document.querySelector("#id_map_latitude").value;
    var map_lng_entry = document.querySelector("#id_map_longitude").value;
    var map_zoom_entry = document.querySelector("#zoomField").value;
    var spatial_init_lat_entry = document.querySelector("#id_spatial_analysis_initial_latitude").value;
    var spatial_init_lng_entry = document.querySelector("#id_spatial_analysis_initial_longitude").value;
    var spatial_fin_lat_entry = document.querySelector("#id_spatial_analysis_final_latitude").value;
    var spatial_fin_lng_entry = document.querySelector("#id_spatial_analysis_final_longitude").value;
    var topic_hierarchy_entry = document.querySelector("#id_wis2box_topic_hierarchy").value;
    var selected_country_entry = document.querySelector("#id_selected_country").value;
    var surface_port_entry = document.querySelector("#id_surface_port").value;
    var surface_database_password_entry = document.querySelector("#id_surface_database_password").value;
    var surface_secret_key_entry = document.querySelector("#id_surface_secret_key").value;

    // remote install mandatory entries
    var remote_host_entry = "";
    var remote_host_password = "";
    var remote_host_conn_password = ""
    var remote_host_root_password = "";

    // optional entries
    var dump_file_path_entry = document.querySelector("#id_data_path").value;
    var dump_ftp_host_entry = document.querySelector("#id_dump_ftp_host").value;
    var dump_ftp_port_entry = document.querySelector("#id_dump_ftp_port").value;
    var dump_ftp_username_entry = document.querySelector("#id_dump_ftp_username").value;
    var dump_ftp_password_entry = document.querySelector("#id_dump_ftp_password").value;
    var dump_ftp_dump_path_entry = document.querySelector("#id_dump_ftp_dump_path").value;
    


    // enable ftp pull option
    var enable_ftp_toggle = document.getElementById("toggle-ftp").checked;

    // local / remote install type option
    var local_install = true;
    if (document.querySelector("#id_host")) {
        var local_install = false;

        // remote install mandatory entries
        var remote_host_entry = document.querySelector("#id_host").value;
        var remote_host_conn_password = document.querySelector("#id_remote_connect_password").value;
        var remote_host_root_password = document.querySelector("#id_root_password").value;
    }

    // backup data option
    var backup_data_option = true;
    if (document.querySelector(`input[name="with_data"]:checked`).value == "no") {
        backup_data_option = false;
    }


    // Ensure all requred information is filled
    const existingUsers = backup_data_option && !document.getElementById("id_new_admin").checked;
    if(encryption_key_entry && (existingUsers || (admin_name_entry && admin_email_entry &&
        admin_password_entry && admin_confirm_password_entry && admin_passwords_match)) &&
        timezone_name_entry && timezone_offset_entry && map_lat_entry && map_lng_entry && 
        map_zoom_entry && spatial_init_lat_entry && spatial_init_lng_entry && spatial_fin_lat_entry && 
        spatial_fin_lng_entry && topic_hierarchy_entry && selected_country_entry && surface_install_path_entry &&
        surface_database_password_entry && surface_port_entry && surface_secret_key_entry) 
    {
        // check unique remote install options, if remote install option has been selected.
        if (!local_install) {
            if (!remote_host_entry || !remote_host_conn_password || !remote_host_root_password) {

                return false;
   
            }
        }

        // check for options related to the backup data options
        if (backup_data_option && !enable_ftp_toggle) {
            // check that the data path has been added if local install and backup data option has been set to "yes"
            if (!dump_file_path_entry) {
                return false
            }
        }

        // check if ftp option has been enabled. If it has, confirm the ftp details
        if (backup_data_option && enable_ftp_toggle) {
            if (!dump_ftp_host_entry || !dump_ftp_port_entry || !dump_ftp_username_entry || !dump_ftp_password_entry || !dump_ftp_dump_path_entry) {
                return false;
            }
        }

        return true;
    }


    return false;
}


// JavaScript to toggle visibility of the retrieve dump via FTP div
document.getElementById("toggle-ftp").addEventListener("change", function() {
    var FTPdetailsDiv = document.getElementById("ftp-details");
    var ManDetailsDiv = document.getElementById("manual-dump-details");

    if (this.checked) {
        FTPdetailsDiv.style.display = "block";
        ManDetailsDiv.style.display = "none";

        // reset the data dump file option
        document.querySelector("#id_data_path").value = "";
    } else {
        FTPdetailsDiv.style.display = "none";
        ManDetailsDiv.style.display = "block";

        // reset the ftp details when the option is disabled
        document.querySelector("#id_dump_ftp_host").value = "";
        document.querySelector("#id_dump_ftp_port").value = "";
        document.querySelector("#id_dump_ftp_username").value = "";
        document.querySelector("#id_dump_ftp_password").value = "";
        document.querySelector("#id_dump_ftp_dump_path").value = "";
    }
});


function isRestoreMode() {
    return document.getElementById("installation").elements.with_data.value === "yes";
}

// Fxn to generate the surface encryption key
function generateEncryptionKey() {
    if (isRestoreMode()) return;
    fetch('gen-key/')
    .then(response => response.json())
    .then(data => {
        if (isRestoreMode()) return;
        if (data.key) {
            document.querySelector("#id_surface_encryption_key").value = data.key;
        } else {
            alert("Failed to generate key.");
        }
    })
    .catch(error => console.error("Error fetching encryption key:", error));
}

// Fxn to generate the surface database password
function generateSecretKey() {
    if (isRestoreMode()) return;
    fetch('gen-sec-key/')
    .then(response => response.json())
    .then(data => {
        if (isRestoreMode()) return;
        if (data.key) {
            document.querySelector("#id_surface_secret_key").value = data.key;
        } else {
            alert("Failed to generate password.");
        }
    })
    .catch(error => console.error("Error fetching generated key:", error));
}

// Fxn to generate the surface database password
function generateDatabasePassword() {
    if (isRestoreMode()) return;
    fetch('gen-pwd/')
    .then(response => response.json())
    .then(data => {
        if (isRestoreMode()) return;
        if (data.pwd) {
            document.querySelector("#id_surface_database_password").value = data.pwd;
        } else {
            alert("Failed to generate password.");
        }
    })
    .catch(error => console.error("Error fetching generated password:", error));
}

// get csrftoken
function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== "") {
    const cookies = document.cookie.split(";");
    for (let cookie of cookies) {
      cookie = cookie.trim();
      if (cookie.startsWith(name + "=")) {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}


// test the ftp connection to make sure the file exists on the ftp server
document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("test-ftp-button");
    const result = document.getElementById("test-ftp-result");
    const spinner = document.querySelector(".ftp-spinner");

    button.addEventListener("click", () => {
        // Hide result and show spinner
        result.style.display = "none";
        spinner.style.display = "inline-block";

        // Gather form data
        const data = new FormData();
        data.append("host", document.getElementById("id_dump_ftp_host").value);
        data.append("port", document.getElementById("id_dump_ftp_port").value);
        data.append("username", document.getElementById("id_dump_ftp_username").value);
        data.append("password", document.getElementById("id_dump_ftp_password").value);
        data.append("dump_path", document.getElementById("id_dump_ftp_dump_path").value);

        // Send request
        fetch("test-ftp/", {
            method: "POST",
            headers: {
                "X-CSRFToken": getCookie("csrftoken"),
            },
            body: data,
        })
        .then(response => response.json())
        .then(data => {
            spinner.style.display = "none";
            result.textContent = data.message;
            result.style.color = data.status === "success" ? "green" : "var(--error)";
            result.style.display = "block";
        })
        .catch(() => {
            spinner.style.display = "none";
            result.textContent = "An error occurred";
            result.style.color = "var(--error)";
            result.style.display = "block";
        });
    });
});


// Validate admin password
const adminPasswordInput = document.getElementById("id_admin_password");
const confirmAdminPasswordInput = document.getElementById("id_confirm_admin_password");
const message = document.getElementById("password-match-message");

function validatePasswords() {
    const password = adminPasswordInput.value;
    const confirmPassword = confirmAdminPasswordInput.value;

    if (confirmPassword === "") {
        message.textContent = "";
        return;
    }

    if (password === confirmPassword) {
        message.textContent = "Passwords match.";
        message.style.color = "green";
        admin_passwords_match = true; // one of the checks for the save config btn to show up
    } else {
        message.textContent = "Passwords do not match.";
        message.style.color = "var(--error)";
        admin_passwords_match = false; // one of the checks for the save config btn to show up
    }
}

confirmAdminPasswordInput.addEventListener("input", validatePasswords);
adminPasswordInput.addEventListener("input", validatePasswords);